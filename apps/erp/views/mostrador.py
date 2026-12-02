
# views/mostrador.py
# Vista de Mostrador con Filtros por Categoría, Venta Rápida Multi-Cantidad y Escáner de Código de Barras
import streamlit as st
import pandas as pd
from datetime import datetime
from modules.data_manager import (
    get_df,
    load_data,
    append_data,
    normalizar_nombre_clave,
    construir_indice_recetas,
    calcular_lotes_terminados_disponibles,
    descontar_ventas_fifo_lotes,
)
from modules.control_stock_visual import clasificar_familia_producto
from views.recetas import obtener_codigo_vendedor, MAP_CODIGOS_POS


def detectar_categoria(nombre_producto):
    """Detecta la categoría comercial activa sin incluir líneas archivadas."""
    nombre = str(nombre_producto).lower()
    if "mocktail" in nombre:
        return "🍹 Mocktails"
    _, fam_plain, fam_emoji = clasificar_familia_producto(nombre_producto)
    return fam_emoji if fam_plain in ("Sales", "Blends", "Pimientas", "Tés") else "📦 Otros"


def buscar_producto_por_codigo(codigo_escaneado, df_recetas):
    """
    Busca un producto activo por su código de barras escaneado (RM-XXX-YYY o Code128).
    Retorna el nombre oficial del producto si encuentra coincidencia, None si no.
    """
    codigo_limpio = str(codigo_escaneado).strip().upper()
    if not df_recetas.empty and "Archivada" in df_recetas.columns:
        df_act = df_recetas[df_recetas["Archivada"].astype(str).str.strip().str.lower() != "true"]
    else:
        df_act = df_recetas

    # 1. Buscar directo en MAP_CODIGOS_POS (invertido: código -> nombre)
    codigo_a_nombre = {cod_val.upper(): nombre_key for nombre_key, cod_val in MAP_CODIGOS_POS.items()}

    if codigo_limpio in codigo_a_nombre:
        nombre_pos = normalizar_nombre_clave(codigo_a_nombre[codigo_limpio])
        for _, row in df_act.iterrows():
            nom_clean = normalizar_nombre_clave(row["Nombre"])
            if nom_clean == nombre_pos or nom_clean.startswith(nombre_pos.split(" (")[0]):
                return str(row["Nombre"])
        return nombre_pos.title()

    # 2. Buscar en la columna Codigo de recetas
    for _, row in df_act.iterrows():
        cod_receta = str(row.get("Codigo", "")).strip().upper()
        if cod_receta == codigo_limpio:
            return str(row["Nombre"])

    # 3. Buscar generando el código vendedor para cada receta
    for _, row in df_act.iterrows():
        cod_vendedor = obtener_codigo_vendedor(row.get("Codigo"), row["Nombre"]).upper()
        if cod_vendedor == codigo_limpio:
            return str(row["Nombre"])

    return None


def render_mostrador_tab():

    c1, c2 = st.columns([3, 1])
    with c1:
        st.markdown("## 🏘️ Vista de Mostrador (Catálogo Rápido)")
    with c2:
        st.link_button("🧾 Facturar en AFIP/ARCA", "https://www.afip.gob.ar/", use_container_width=True)

    # =============================================
    # ESCÁNER DE CÓDIGO DE BARRAS
    # =============================================
    st.markdown("---")
    col_scan1, col_scan2 = st.columns([3, 1])

    with col_scan1:
        codigo_escaneado = st.text_input(
            "📷 Escanear Código de Barras (USB / Bluetooth)",
            placeholder="Escaneá el código del frasco o escribí RM-XXX-YYY...",
            key="barcode_scanner_input",
            help="Conectá tu lector USB y escaneá el código de barras del frasco. El sistema buscará el producto automáticamente."
        )

    with col_scan2:
        cant_scanner = st.number_input("Cantidad", min_value=1, max_value=50, value=1, key="scanner_qty")

    df_lp = get_df("lotes_produccion")
    df_v = get_df("ventas")
    df_r = get_df("recetas")
    df_stock = calcular_lotes_terminados_disponibles(df_lp, df_v, df_r, incluir_archivados=False)
    _, por_nombre = construir_indice_recetas(df_r)

    # Procesar escaneo
    if codigo_escaneado:
        producto_encontrado = buscar_producto_por_codigo(codigo_escaneado, df_r)

        if producto_encontrado:
            st.success(f"✅ Producto encontrado: **{producto_encontrado}**")
            nom_norm = normalizar_nombre_clave(producto_encontrado)
            rec_row = por_nombre.get(nom_norm)
            rid_scan = str(int(float(rec_row.get("Id", 0)))) if rec_row is not None and str(rec_row.get("Id", "")).strip() else ""
            precio_pvp = float(str(rec_row.get("Precio_Venta", 0)).replace(",", ".") or 0) if rec_row is not None else 0.0

            if not df_stock.empty:
                df_stock_scan = df_stock[df_stock["Producto"].apply(normalizar_nombre_clave) == nom_norm]
                envases_disp = int(df_stock_scan["Envases_Disponibles"].sum()) if not df_stock_scan.empty else 0
                gramaje_g = float(df_stock_scan["Gramaje_Por_Envase"].iloc[0]) if not df_stock_scan.empty else 100.0

                col_info1, col_info2, col_info3 = st.columns(3)
                col_info1.metric("Stock Disponible", f"{envases_disp} un.")
                col_info2.metric("Precio PVP", f"${precio_pvp:,.2f}")
                col_info3.metric("Total Venta", f"${precio_pvp * cant_scanner:,.2f}")

                if envases_disp >= cant_scanner:
                    btn_key = f"scan_sell_{codigo_escaneado}_{cant_scanner}"
                    if st.button(
                        f"🛒 VENDER {cant_scanner} un. de {producto_encontrado} = ${precio_pvp * cant_scanner:,.2f}",
                        key=f"btn_{btn_key}",
                        use_container_width=True,
                        type="primary",
                        disabled=st.session_state.get(btn_key, False),
                    ):
                        st.session_state[btn_key] = True
                        _ejecutar_venta(producto_encontrado, rid_scan, cant_scanner, gramaje_g, precio_pvp)
                else:
                    st.error(f"❌ Stock insuficiente. Solo hay {envases_disp} un. disponibles.")
            else:
                st.warning("No hay stock registrado.")
        else:
            st.error(f"❌ Código **{codigo_escaneado}** no encontrado. Verificá que el código sea correcto.")

    st.markdown("---")

    # =============================================
    # 1. CATÁLOGO DE PRODUCTOS (SINCRONIZADO CON INVENTARIO)
    # =============================================
    col_h1, col_h2 = st.columns([2, 1])
    search_query = col_h1.text_input("🔍 Buscar Producto...", placeholder="Ej: Malbec, Sal, Blend...")
    solo_con_stock = col_h2.checkbox("Solo con Stock", value=True)

    st.markdown("#### Filtrar por Categoría:")
    categorias = ["🏠 Todos", "🧂 Sales", "🌿 Blends", "🌶️ Pimientas", "🍵 Tés"]
    categoria_sel = st.radio("", categorias, horizontal=True, label_visibility="collapsed")

    if df_lp.empty or df_stock.empty:
        st.info("No hay stock registrado. Produzca lotes para verlos aquí.")
        return

    resumen_mostrador = df_stock.groupby(["Id_Receta", "Producto"], as_index=False).agg({
        "Envases_Disponibles": "sum",
        "KG_Disponibles": "sum",
        "Gramaje_Por_Envase": "first",
    })

    # Completar código y precio oficial desde recetas (resolviendo por Id_Receta o nombre normalizado)
    por_id, por_nombre = construir_indice_recetas(df_r)
    precios_list = []
    codigos_list = []
    gram_list = []
    fam_ord_list = []
    cat_list = []

    for _, row in resumen_mostrador.iterrows():
        rid_str = str(row["Id_Receta"]).strip()
        nom_norm = normalizar_nombre_clave(row["Producto"])
        rec_row = por_id.get(rid_str)
        if rec_row is None:
            rec_row = por_nombre.get(nom_norm)
        p_vta = 0.0
        cod_r = ""
        g_r = float(row["Gramaje_Por_Envase"] or 100.0)
        if rec_row is not None:
            try:
                p_vta = float(str(rec_row.get("Precio_Venta", 0)).replace(",", ".") or 0)
            except Exception:
                p_vta = 0.0
            cod_r = str(rec_row.get("Codigo", "")).strip()
            try:
                gv = float(str(rec_row.get("Gramaje_Venta", 0)).replace(",", ".") or 0)
                if g_r <= 0 and gv > 0:
                    g_r = gv
            except Exception:
                pass
        fam_ord, _, _ = clasificar_familia_producto(row["Producto"])
        precios_list.append(p_vta)
        codigos_list.append(cod_r)
        gram_list.append(g_r)
        fam_ord_list.append(fam_ord)
        cat_list.append(detectar_categoria(row["Producto"]))

    resumen_mostrador["Precio_Venta"] = precios_list
    resumen_mostrador["Codigo"] = codigos_list
    resumen_mostrador["Gramaje_Mostrar"] = gram_list
    resumen_mostrador["Orden_Familia"] = fam_ord_list
    resumen_mostrador["Categoria"] = cat_list
    resumen_mostrador = resumen_mostrador.sort_values(["Orden_Familia", "Producto"]).reset_index(drop=True)

    # Aplicar Filtros
    if search_query:
        q_norm = normalizar_nombre_clave(search_query)
        resumen_mostrador = resumen_mostrador[
            resumen_mostrador["Producto"].apply(normalizar_nombre_clave).str.contains(q_norm, regex=False)
        ]

    if solo_con_stock:
        resumen_mostrador = resumen_mostrador[resumen_mostrador["Envases_Disponibles"] > 0]

    if categoria_sel != "🏠 Todos":
        resumen_mostrador = resumen_mostrador[resumen_mostrador["Categoria"] == categoria_sel]

    if resumen_mostrador.empty:
        st.warning("No se encontraron productos con los filtros seleccionados.")
    else:
        total_env_visibles = int(resumen_mostrador["Envases_Disponibles"].sum())
        st.markdown(f"##### Mostrando {len(resumen_mostrador)} producto(s) · Total en stock visible: **{total_env_visibles} envases**")

        cols = st.columns(3)
        for i, (_, prod) in enumerate(resumen_mostrador.iterrows()):
            with cols[i % 3]:
                producto_nombre = prod["Producto"]
                rid_prod = prod["Id_Receta"]
                precio_pvp = float(prod["Precio_Venta"])
                stock_units = int(prod["Envases_Disponibles"])
                codigo = obtener_codigo_vendedor(prod["Codigo"], producto_nombre)
                categoria = prod["Categoria"]
                gramaje = int(prod["Gramaje_Mostrar"]) if pd.notna(prod["Gramaje_Mostrar"]) else 0

                stock_color = "#28a745" if stock_units > 5 else ("#ffc107" if stock_units > 0 else "#dc3545")

                st.markdown(f"""
                <div style="
                    border: 1px solid #ddd;
                    border-radius: 12px;
                    padding: 15px;
                    margin-bottom: 15px;
                    background-color: #f9f9f9;
                    box-shadow: 2px 2px 8px rgba(0,0,0,0.05);
                    min-height: 200px;
                ">
                    <div style="display: flex; justify-content: space-between; align-items: center;">
                        <span style="font-size: 0.8em; background: #eee; padding: 2px 8px; border-radius: 10px;">{categoria}</span>
                        <span style="font-size: 0.75em; color: #999;">{gramaje}g</span>
                    </div>
                    <h4 style="margin: 8px 0 5px 0; color: #b01a1a; font-size: 1.1em;">{producto_nombre}</h4>
                    <p style="margin: 0; color: #666; font-size: 0.8em;">Código: {codigo}</p>
                    <hr style="margin: 10px 0; border: 0.5px solid #eee;">
                    <div style="display: flex; justify-content: space-between; align-items: end;">
                        <div>
                            <span style="font-size: 0.7em; color: #888;">STOCK</span><br>
                            <span style="font-size: 1.1em; font-weight: bold; color: {stock_color};">
                                {stock_units} un.
                            </span>
                        </div>
                        <div style="text-align: right;">
                            <span style="font-size: 0.7em; color: #888;">PRECIO PVP</span><br>
                            <span style="font-size: 1.3em; font-weight: bold; color: #333;">
                                ${precio_pvp:,.2f}
                            </span>
                        </div>
                    </div>
                </div>
                """, unsafe_allow_html=True)

                if stock_units > 0:
                    col_qty, col_btn = st.columns([1, 2])

                    with col_qty:
                        cantidad = st.number_input(
                            "Cant.",
                            min_value=1,
                            max_value=stock_units,
                            value=1,
                            key=f"qty_{rid_prod}_{i}",
                            label_visibility="collapsed"
                        )

                    with col_btn:
                        lock_key = f"lock_venta_{rid_prod}_{producto_nombre}"
                        if st.button(
                            f"🛒 Vender {cantidad} un.",
                            key=f"venta_rapida_{rid_prod}_{i}",
                            use_container_width=True,
                            disabled=st.session_state.get(lock_key, False)
                        ):
                            st.session_state[lock_key] = True
                            _ejecutar_venta(producto_nombre, rid_prod, cantidad, gramaje, precio_pvp)

                elif stock_units == 0:
                    st.button("❌ Sin Stock", key=f"sin_stock_{rid_prod}_{i}", disabled=True, use_container_width=True)


def _ejecutar_venta(producto_nombre, id_receta, cantidad, gramaje_g, precio_pvp):
    """
    Registra la venta en Google Sheets descontando FIFO sobre los lotes activos disponibles
    con datos frescos, evitando negativos en lotes cuando hay más de un lote en stock.
    """
    df_ventas_fresco = load_data("ventas")
    df_lp_fresco = load_data("lotes_produccion")
    df_r_fresco = load_data("recetas")
    df_disp = calcular_lotes_terminados_disponibles(df_lp_fresco, df_ventas_fresco, df_r_fresco, incluir_archivados=True)

    rem_id = f"MOS-{datetime.now().strftime('%y%m%d-%H%M%S')}"
    nuevas_filas = descontar_ventas_fifo_lotes(
        nombre_producto=producto_nombre,
        id_receta=id_receta,
        cantidad_envases=int(cantidad),
        df_lotes_disp=df_disp,
        df_r=df_r_fresco,
        precio_unit_cliente=float(precio_pvp),
        cliente="Mostrador",
        forma_pago="Efectivo",
        vendedor="Rojo Malbec (Directo)",
        remito_id=rem_id,
        fecha_venta=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        precio_base_rm_unit=float(precio_pvp),
        estado_comision="Pagada",
        allow_overdraw=True,
        gramaje_fallback=gramaje_g,
    )

    if not nuevas_filas:
        st.error("No se pudo registrar la venta por falta de información del producto.")
        return

    append_data("ventas", pd.DataFrame(nuevas_filas))
    st.session_state["ventas"] = load_data("ventas")
    st.session_state["lotes_produccion"] = df_lp_fresco

    keys_to_clean = [k for k in st.session_state if k.startswith("lock_venta_") or k.startswith("scan_sell_")]
    for k in keys_to_clean:
        del st.session_state[k]

    st.success(f"✅ ¡Vendido! {cantidad} x {producto_nombre} = ${float(precio_pvp) * int(cantidad):,.2f}")
    st.rerun()


if __name__ == "__main__":
    render_mostrador_tab()
