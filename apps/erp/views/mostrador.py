# views/mostrador.py
"""
Vista de Mostrador POS y Centro Operativo Rojo Malbec.
Incluye barra ejecutiva de alertas, buscador unificado (nombre o código de barras),
catálogo limpio en tema oscuro y Ticket / Caja multi-producto con ajuste de combos/promos.
"""
import html
from datetime import datetime

import pandas as pd
import streamlit as st

from modules.data_manager import (
    RECETA_CAT_ORDER_MAP,
    append_data,
    calcular_lotes_terminados_disponibles,
    calcular_stock_actual,
    clasificar_categoria_receta,
    construir_indice_recetas,
    descontar_ventas_fifo_lotes,
    es_receta_archivada,
    get_df,
    load_data,
    normalizar_nombre_clave,
)
from views.recetas import MAP_CODIGOS_POS, obtener_codigo_vendedor


def detectar_categoria(nombre_producto):
    """Clasifica el producto en la línea comercial oficial (Sales, Blends, Pimientas, Tés)."""
    return clasificar_categoria_receta(nombre_producto)


def _to_float(val, default=0.0):
    if val is None or pd.isna(val):
        return default
    try:
        return float(str(val).replace(",", ".").strip() or default)
    except Exception:
        return default


def buscar_producto_por_codigo(codigo_escaneado, df_recetas):
    """
    Busca un producto activo por su código de barras escaneado (RM-XXX-YYY o código interno).
    Retorna el nombre oficial del producto si encuentra coincidencia, None si no.
    """
    codigo_limpio = str(codigo_escaneado or "").strip().upper()
    if not codigo_limpio or df_recetas is None or df_recetas.empty:
        return None

    if "Archivada" in df_recetas.columns:
        df_act = df_recetas[~df_recetas["Archivada"].apply(es_receta_archivada)]
    else:
        df_act = df_recetas

    codigo_a_nombre = {cod_val.upper(): nombre_key for nombre_key, cod_val in MAP_CODIGOS_POS.items()}
    if codigo_limpio in codigo_a_nombre:
        nombre_pos = normalizar_nombre_clave(codigo_a_nombre[codigo_limpio])
        for _, row in df_act.iterrows():
            nom_clean = normalizar_nombre_clave(row["Nombre"])
            if nom_clean == nombre_pos or nom_clean.startswith(nombre_pos.split(" (")[0]):
                return str(row["Nombre"])

    for _, row in df_act.iterrows():
        cod_receta = str(row.get("Codigo", "")).strip().upper()
        if cod_receta == codigo_limpio:
            return str(row["Nombre"])

    for _, row in df_act.iterrows():
        cod_vendedor = obtener_codigo_vendedor(row.get("Codigo"), row["Nombre"]).upper()
        if cod_vendedor == codigo_limpio:
            return str(row["Nombre"])

    return None


def _construir_catalogo_mostrador(df_r, df_stock):
    """Construye la tabla limpia de productos activos ordenados por categoría y nombre."""
    por_id, por_nombre = construir_indice_recetas(df_r)

    stock_map = {}
    if df_stock is not None and not df_stock.empty:
        agr = df_stock.groupby(["Id_Receta", "Producto"], as_index=False).agg({
            "Envases_Disponibles": "sum",
            "KG_Disponibles": "sum",
            "Gramaje_Por_Envase": "first",
        })
        for _, srow in agr.iterrows():
            key_n = normalizar_nombre_clave(srow["Producto"])
            stock_map[key_n] = srow

    filas = []
    if df_r is None or df_r.empty:
        return pd.DataFrame()

    for _, rec in df_r.iterrows():
        if es_receta_archivada(rec.get("Archivada", "")):
            continue
        nombre = str(rec.get("Nombre", "")).strip()
        if not nombre:
            continue
        nom_norm = normalizar_nombre_clave(nombre)
        rid_val = rec.get("Id", "")
        rid_str = str(int(_to_float(rid_val, 0))) if _to_float(rid_val, 0) > 0 else str(rid_val).strip()

        s_info = stock_map.get(nom_norm)
        env_disp = int(s_info["Envases_Disponibles"]) if s_info is not None else 0
        kg_disp = float(s_info["KG_Disponibles"]) if s_info is not None else 0.0
        gramaje_lote = float(s_info["Gramaje_Por_Envase"]) if s_info is not None else 0.0
        gramaje_rec = _to_float(rec.get("Gramaje_Venta", 0.0), 0.0)
        gramaje = int(gramaje_lote if gramaje_lote > 0 else (gramaje_rec if gramaje_rec > 0 else 100.0))

        precio_pvp = _to_float(rec.get("Precio_Venta", 0.0), 0.0)
        cod_vendedor = obtener_codigo_vendedor(rec.get("Codigo"), nombre)
        cat = detectar_categoria(nombre)

        filas.append({
            "Id_Receta": rid_str,
            "Producto": nombre,
            "Producto_Norm": nom_norm,
            "Categoria": cat,
            "Cat_Order": RECETA_CAT_ORDER_MAP.get(cat, 99),
            "Codigo": cod_vendedor,
            "Gramaje": gramaje,
            "Envases_Disponibles": env_disp,
            "KG_Disponibles": kg_disp,
            "Precio_Venta": precio_pvp,
        })

    if not filas:
        return pd.DataFrame()

    df_cat = pd.DataFrame(filas).drop_duplicates(subset=["Producto_Norm"]).sort_values(
        ["Cat_Order", "Producto_Norm"]
    ).reset_index(drop=True)
    return df_cat


def _calcular_metricas_tablero(df_cat, df_i, df_sl, df_v, df_b2b, df_buzon, df_rd=None):
    """Calcula los 4 KPIs gerenciales y listas de alertas para la barra superior."""
    total_env = int(df_cat["Envases_Disponibles"].sum()) if not df_cat.empty else 0
    prods_bajos = []
    prods_agotados = []
    if not df_cat.empty:
        for _, r in df_cat.iterrows():
            u = int(r["Envases_Disponibles"])
            if u == 0:
                prods_agotados.append(str(r["Producto"]))
            elif u < 5:
                prods_bajos.append(f"{r['Producto']} ({u} u.)")

    # Stock crítico MP (filtrado a materias primas e insumos usados en recetas activas)
    ings_activos = None
    if df_rd is not None and not df_rd.empty and not df_cat.empty:
        ids_activos = set(df_cat["Id_Receta"].astype(str).str.strip())
        rd_ids = df_rd["Id_Receta"].apply(lambda x: str(int(_to_float(x, 0))) if _to_float(x, 0) > 0 else str(x).strip())
        ings_activos = set(df_rd[rd_ids.isin(ids_activos)]["Ingrediente"].astype(str).str.strip())

    mp_criticas = []
    if df_i is not None and not df_i.empty:
        df_mp = calcular_stock_actual(df_sl, df_i)
        if not df_mp.empty:
            for _, mrow in df_mp.iterrows():
                nom_m = str(mrow.get("Ingrediente", "")).strip()
                if ings_activos is not None and nom_m not in ings_activos:
                    continue
                if float(mrow.get("Stock_Actual", 0.0) or 0.0) <= 0:
                    mp_criticas.append(nom_m)

    # Pedidos B2B / Buzón POS pendientes
    b2b_pend = 0
    if df_b2b is not None and not df_b2b.empty and "Estado" in df_b2b.columns:
        estados_ok = {"completado", "entregado", "cancelado", "procesado", "cerrado"}
        b2b_pend = int(df_b2b["Estado"].apply(lambda s: str(s).strip().lower() not in estados_ok).sum())

    buzon_pend = 0
    if df_buzon is not None and not df_buzon.empty and "Estado" in df_buzon.columns:
        buzon_pend = int((df_buzon["Estado"].astype(str).str.strip().str.upper() != "PROCESADO").sum())

    total_pend = b2b_pend + buzon_pend

    # Ventas del día y mes actual
    hoy = datetime.now().date()
    ventas_hoy_monto = 0.0
    ventas_mes_monto = 0.0
    remitos_hoy = set()
    if df_v is not None and not df_v.empty and "Fecha_Venta" in df_v.columns:
        fechas = pd.to_datetime(df_v["Fecha_Venta"], errors="coerce")
        for idx, fv in enumerate(fechas):
            if pd.isna(fv):
                continue
            row_v = df_v.iloc[idx]
            fact = _to_float(row_v.get("Precio_Facturado_Cliente", 0.0))
            if fact <= 0:
                fact = _to_float(row_v.get("Precio_Total", 0.0))
            if fv.year == hoy.year and fv.month == hoy.month:
                ventas_mes_monto += fact
            if fv.date() == hoy:
                ventas_hoy_monto += fact
                rem = str(row_v.get("Remito_ID", "")).strip()
                if rem:
                    remitos_hoy.add(rem)

    return {
        "total_env": total_env,
        "prods_bajos": prods_bajos,
        "prods_agotados": prods_agotados,
        "mp_criticas": mp_criticas,
        "b2b_pend": b2b_pend,
        "buzon_pend": buzon_pend,
        "total_pend": total_pend,
        "ventas_hoy_monto": ventas_hoy_monto,
        "ventas_mes_monto": ventas_mes_monto,
        "remitos_hoy_count": len(remitos_hoy),
    }


def _render_barra_ejecutiva(kpis):
    """Dibuja la barra compacta con el pulso operativo del día en 4 tarjetas estilo Rojo Malbec Lab."""
    cant_alertas_term = len(kpis["prods_bajos"]) + len(kpis["prods_agotados"])
    color_term = "#4ade80" if cant_alertas_term == 0 else "#fbbf24"
    sub_term = (
        "Todos los activos con saldo"
        if cant_alertas_term == 0
        else f"{len(kpis['prods_bajos'])} bajos (&lt;5 u.) · {len(kpis['prods_agotados'])} en 0"
    )

    n_mp = len(kpis["mp_criticas"])
    color_mp = "#4ade80" if n_mp == 0 else "#f87171"
    sub_mp = "Sin faltantes en Stock MP" if n_mp == 0 else "Revisar Stock MP antes de producir"

    n_pend = kpis["total_pend"]
    color_pend = "#a1a1aa" if n_pend == 0 else "#fbbf24"
    sub_pend = (
        "Sin pendientes B2B / POS"
        if n_pend == 0
        else f"{kpis['b2b_pend']} B2B · {kpis['buzon_pend']} Buzón POS"
    )

    st.markdown(
        f"""
        <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(200px, 1fr)); gap:10px; margin:8px 0 12px 0;">
            <div style="background:#1c1c1e; border:1px solid #2e2e36; border-radius:11px; padding:12px 15px;">
                <div style="font-size:0.75rem; text-transform:uppercase; letter-spacing:0.06em; color:#a1a1aa; font-weight:600;">📦 Envases Listos</div>
                <div style="font-size:1.45rem; font-weight:700; color:#ffffff; margin:3px 0;">{kpis['total_env']:,} u.</div>
                <div style="font-size:0.78rem; color:{color_term};">{sub_term}</div>
            </div>
            <div style="background:#1c1c1e; border:1px solid #2e2e36; border-radius:11px; padding:12px 15px;">
                <div style="font-size:0.75rem; text-transform:uppercase; letter-spacing:0.06em; color:#a1a1aa; font-weight:600;">🧂 Stock MP en Cero</div>
                <div style="font-size:1.45rem; font-weight:700; color:{color_mp}; margin:3px 0;">{n_mp} ítems</div>
                <div style="font-size:0.78rem; color:#a1a1aa;">{sub_mp}</div>
            </div>
            <div style="background:#1c1c1e; border:1px solid #2e2e36; border-radius:11px; padding:12px 15px;">
                <div style="font-size:0.75rem; text-transform:uppercase; letter-spacing:0.06em; color:#a1a1aa; font-weight:600;">🤝 Pedidos Pendientes</div>
                <div style="font-size:1.45rem; font-weight:700; color:{color_pend}; margin:3px 0;">{n_pend}</div>
                <div style="font-size:0.78rem; color:#a1a1aa;">{sub_pend}</div>
            </div>
            <div style="background:#1c1c1e; border:1px solid #2e2e36; border-left:3px solid #d4af37; border-radius:11px; padding:12px 15px;">
                <div style="font-size:0.75rem; text-transform:uppercase; letter-spacing:0.06em; color:#d4af37; font-weight:700;">💰 Ventas Hoy / Mes</div>
                <div style="font-size:1.45rem; font-weight:700; color:#ffffff; margin:3px 0;">${kpis['ventas_hoy_monto']:,.0f}</div>
                <div style="font-size:0.78rem; color:#a1a1aa;">{kpis['remitos_hoy_count']} remito(s) hoy · Mes: ${kpis['ventas_mes_monto']:,.0f}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if cant_alertas_term > 0 or n_mp > 0:
        with st.expander(f"🔔 Ver alertas operativas ({cant_alertas_term} terminados · {n_mp} MP)", expanded=False):
            c_a1, c_a2 = st.columns(2)
            with c_a1:
                if kpis["prods_bajos"]:
                    st.markdown("**⚠️ Envases bajos (< 5 u.):** " + ", ".join(kpis["prods_bajos"]))
                if kpis["prods_agotados"]:
                    st.markdown("**❌ Sin envases en stock:** " + ", ".join(kpis["prods_agotados"]))
            with c_a2:
                if kpis["mp_criticas"]:
                    st.markdown("**🧂 Ingredientes / Insumos MP con stock <= 0:** " + ", ".join(kpis["mp_criticas"][:20]))


def _agregar_item_ticket(prod_row, cant_sumar=1):
    """Agrega o incrementa un producto en el Ticket activo respetando el límite de stock."""
    if "mostrador_ticket" not in st.session_state:
        st.session_state["mostrador_ticket"] = {}
    ticket = st.session_state["mostrador_ticket"]
    nombre = str(prod_row["Producto"])
    stock_max = int(prod_row.get("Envases_Disponibles", 0))

    actual = ticket.get(nombre)
    cant_actual = int(actual["cantidad"]) if actual else 0
    nueva_cant = cant_actual + int(cant_sumar)
    if stock_max > 0:
        nueva_cant = min(nueva_cant, stock_max)
    else:
        nueva_cant = max(1, nueva_cant)

    ticket[nombre] = {
        "tipo": "envase",
        "nombre": nombre,
        "id_receta": str(prod_row.get("Id_Receta", "")),
        "gramaje_g": float(prod_row.get("Gramaje", 100.0)),
        "precio_lista": float(prod_row.get("Precio_Venta", 0.0)),
        "stock_disp": stock_max,
        "cantidad": nueva_cant,
    }
    st.session_state["mostrador_ticket"] = ticket
    st.session_state["mostrador_sync_total"] = True


def _ejecutar_venta_ticket(items_ticket, total_cobrar, cliente, forma_pago):
    """
    Graba en Google Sheets un Ticket completo multi-producto en un único Remito_ID,
    prorrateando descuentos/combos para mantener la Ganancia_Neta real y descontando FIFO.
    """
    if not items_ticket:
        st.error("El ticket está vacío.")
        return

    df_ventas_fresco = load_data("ventas")
    df_lp_fresco = load_data("lotes_produccion")
    df_r_fresco = load_data("recetas")
    df_disp = calcular_lotes_terminados_disponibles(df_lp_fresco, df_ventas_fresco, df_r_fresco, incluir_archivados=True)

    rem_id = f"MOS-{datetime.now().strftime('%y%m%d-%H%M%S')}"
    fecha_vta = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    subtotal_lista = sum(float(it["precio_lista"]) * int(it["cantidad"]) for it in items_ticket)
    factor_ajuste = (float(total_cobrar) / subtotal_lista) if subtotal_lista > 0 else 1.0

    todas_las_filas = []
    for it in items_ticket:
        cant_u = int(it["cantidad"])
        if cant_u <= 0:
            continue
        precio_real_unit = round(float(it["precio_lista"]) * factor_ajuste, 2)
        if subtotal_lista <= 0 and len(items_ticket) == 1:
            precio_real_unit = round(float(total_cobrar) / cant_u, 2)

        filas_item = descontar_ventas_fifo_lotes(
            nombre_producto=it["nombre"],
            id_receta=it["id_receta"],
            cantidad_envases=cant_u,
            df_lotes_disp=df_disp,
            df_r=df_r_fresco,
            precio_unit_cliente=precio_real_unit,
            cliente=cliente,
            forma_pago=forma_pago,
            vendedor="Rojo Malbec (Directo)",
            remito_id=rem_id,
            fecha_venta=fecha_vta,
            precio_base_rm_unit=precio_real_unit,
            estado_comision="Pagada",
            allow_overdraw=True,
            gramaje_fallback=float(it.get("gramaje_g", 100.0)),
        )
        if filas_item:
            todas_las_filas.extend(filas_item)

    if not todas_las_filas:
        st.error("No se pudo registrar la venta. Verificá los datos del ticket.")
        return

    append_data("ventas", pd.DataFrame(todas_las_filas))
    st.session_state["ventas"] = load_data("ventas")
    st.session_state["lotes_produccion"] = df_lp_fresco
    st.session_state["mostrador_ticket"] = {}
    st.session_state.pop("mostrador_total_cobrar", None)
    st.session_state["mostrador_ultimo_remito"] = (
        f"✅ Venta cobrada · Remito **{rem_id}** · "
        f"{sum(int(x['cantidad']) for x in items_ticket)} envases · "
        f"**${float(total_cobrar):,.0f}** ({forma_pago} · {cliente})"
    )
    st.rerun()


def render_mostrador_tab():
    """Renderiza el Escritorio Operativo y Caja Split-View de Mostrador."""
    c_hdr1, c_hdr2 = st.columns([3.2, 1])
    with c_hdr1:
        st.markdown("## 🏠 Mostrador & Centro Operativo")
    with c_hdr2:
        st.link_button("🧾 Facturar en ARCA / AFIP", "https://www.afip.gob.ar/", use_container_width=True)

    df_lp = get_df("lotes_produccion")
    df_v = get_df("ventas")
    df_r = get_df("recetas")
    df_rd = get_df("recetas_det")
    df_i = get_df("ingredientes")
    df_sl = get_df("stock_log")
    df_c = get_df("clientes")
    df_b2b = get_df("Pedidos_B2B")
    df_buzon = get_df("Buzon_POS")

    df_stock = calcular_lotes_terminados_disponibles(df_lp, df_v, df_r, incluir_archivados=False)
    df_cat = _construir_catalogo_mostrador(df_r, df_stock)

    # 1. Barra Ejecutiva (4 KPIs + alertas)
    kpis = _calcular_metricas_tablero(df_cat, df_i, df_sl, df_v, df_b2b, df_buzon, df_rd=df_rd)
    _render_barra_ejecutiva(kpis)

    if st.session_state.get("mostrador_ultimo_remito"):
        st.success(st.session_state.pop("mostrador_ultimo_remito"))

    if df_cat.empty:
        st.info("No hay recetas activas cargadas en RojoMalbec DB.")
        return

    if "mostrador_ticket" not in st.session_state:
        st.session_state["mostrador_ticket"] = {}

    # 2. Split View: Izquierda (Catálogo + Buscador/Escáner) | Derecha (Ticket Multi-Producto)
    col_cat, col_ticket = st.columns([1.65, 1.15], gap="large")

    with col_cat:
        c_busq, c_chk = st.columns([2.6, 1.0])
        query_pos = c_busq.text_input(
            "🔍 Buscar producto o escanear código de barras",
            placeholder="Ej: Malbec, Za'atar, o escaneá RM-SAL-MTA...",
            key="mos_buscador_unico",
        ).strip()
        solo_con_stock = c_chk.checkbox("Solo con Stock", value=True, key="mos_solo_stock")

        # Si el buscador coincide exacto con un código de barras, ofrecer agregado en 1 clic
        if query_pos:
            prod_scan = buscar_producto_por_codigo(query_pos, df_r)
            if prod_scan:
                fila_scan = df_cat[df_cat["Producto"] == prod_scan]
                if not fila_scan.empty:
                    r_sc = fila_scan.iloc[0]
                    st_sc = int(r_sc["Envases_Disponibles"])
                    c_sc1, c_sc2 = st.columns([2.5, 1.2])
                    c_sc1.info(
                        f"📷 Código detectado: **{prod_scan}** · Stock: **{st_sc} u.** · "
                        f"PVP: **${float(r_sc['Precio_Venta']):,.0f}**"
                    )
                    if st_sc > 0:
                        if c_sc2.button("⚡ Sumar al Ticket", key=f"mos_scan_add_{r_sc['Id_Receta']}", type="primary", use_container_width=True):
                            _agregar_item_ticket(r_sc, 1)
                            st.rerun()

        categorias = ["🏠 Todos", "🧂 Sales", "🌿 Blends", "🌶️ Pimientas", "🍵 Tés"]
        categoria_sel = st.radio(
            "Categoría",
            categorias,
            horizontal=True,
            label_visibility="collapsed",
            key="mos_cat_radio",
        )

        df_vis = df_cat.copy()
        if query_pos:
            q_norm = normalizar_nombre_clave(query_pos)
            mask_nom = df_vis["Producto_Norm"].str.contains(q_norm, regex=False)
            mask_cod = df_vis["Codigo"].astype(str).str.upper().str.contains(query_pos.upper(), regex=False)
            df_vis = df_vis[mask_nom | mask_cod]
        if solo_con_stock:
            df_vis = df_vis[df_vis["Envases_Disponibles"] > 0]
        if categoria_sel != "🏠 Todos":
            df_vis = df_vis[df_vis["Categoria"] == categoria_sel]

        if df_vis.empty:
            st.warning("No hay productos que coincidan con esos filtros.")
        else:
            env_vis = int(df_vis["Envases_Disponibles"].sum())
            st.caption(f"Mostrando **{len(df_vis)}** productos · **{env_vis}** envases en stock visible")

            cols_grid = st.columns(2)
            ticket_map = st.session_state["mostrador_ticket"]

            for idx, (_, prod) in enumerate(df_vis.iterrows()):
                with cols_grid[idx % 2]:
                    nom_p = str(prod["Producto"])
                    nom_esc = html.escape(nom_p)
                    cod_p = html.escape(str(prod["Codigo"]))
                    cat_p = html.escape(str(prod["Categoria"]))
                    gram_p = int(prod["Gramaje"])
                    st_u = int(prod["Envases_Disponibles"])
                    pvp_u = float(prod["Precio_Venta"])
                    en_tkt = int(ticket_map.get(nom_p, {}).get("cantidad", 0))

                    st_col = "#4ade80" if st_u > 5 else ("#fbbf24" if st_u > 0 else "#f87171")
                    borde_card = "#d4af37" if en_tkt > 0 else "#2e2e36"
                    badge_tkt = (
                        f'<span style="background:rgba(212,175,55,0.18);color:#d4af37;padding:2px 7px;border-radius:6px;font-size:0.72rem;font-weight:700;">En ticket: {en_tkt}</span>'
                        if en_tkt > 0
                        else f'<span style="font-size:0.76rem;color:#a1a1aa;">{gram_p} g</span>'
                    )

                    st.markdown(
                        f"""
                        <div style="
                            background:#1c1c1e;
                            border:1px solid {borde_card};
                            border-radius:11px;
                            padding:12px 14px;
                            margin-bottom:6px;
                        ">
                            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:5px;">
                                <span style="font-size:0.74rem;color:#d4af37;font-weight:600;">{cat_p}</span>
                                {badge_tkt}
                            </div>
                            <div style="font-weight:700;font-size:0.98rem;color:#ffffff;line-height:1.25;min-height:2.4em;">{nom_esc}</div>
                            <div style="font-size:0.74rem;color:#a1a1aa;margin-top:2px;">Cód: {cod_p}</div>
                            <div style="display:flex;justify-content:space-between;align-items:baseline;margin-top:9px;padding-top:8px;border-top:1px solid #2b2b33;">
                                <span style="font-size:0.86rem;font-weight:700;color:{st_col};">Stock: {st_u} u.</span>
                                <span style="font-size:1.12rem;font-weight:700;color:#ffffff;">${pvp_u:,.0f}</span>
                            </div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )

                    if st_u > 0:
                        puede_sumar = en_tkt < st_u
                        lbl_btn = f"➕ Sumar ({en_tkt})" if en_tkt > 0 else "➕ Agregar"
                        if st.button(
                            lbl_btn,
                            key=f"mos_add_{prod['Id_Receta']}_{idx}",
                            use_container_width=True,
                            disabled=not puede_sumar,
                        ):
                            _agregar_item_ticket(prod, 1)
                            st.rerun()
                    else:
                        st.button("Sin stock", key=f"mos_nostk_{prod['Id_Receta']}_{idx}", disabled=True, use_container_width=True)

    with col_ticket:
        st.markdown(
            """
            <div style="background:#1c1c1e;border:1px solid #2e2e36;border-top:3px solid #9e1b32;border-radius:12px;padding:12px 14px;margin-bottom:10px;">
                <div style="font-size:1.05rem;font-weight:700;color:#ffffff;">🧾 Ticket de Venta Actual</div>
                <div style="font-size:0.78rem;color:#a1a1aa;">Armá la compra completa antes de confirmar el descuento FIFO.</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        ticket = st.session_state["mostrador_ticket"]
        if not ticket:
            st.info("El ticket está vacío. Tocá **➕ Agregar** en los productos de la izquierda o escaneá un código de barras.")
        else:
            items_lista = list(ticket.values())
            subtotal_lista = 0.0
            total_unidades = 0

            for it in items_lista:
                nom_i = it["nombre"]
                cant_i = int(it["cantidad"])
                p_u = float(it["precio_lista"])
                st_max = int(it.get("stock_disp", 999))
                sub_i = p_u * cant_i
                subtotal_lista += sub_i
                total_unidades += cant_i

                c_t1, c_t2, c_t3, c_t4, c_t5 = st.columns([2.2, 0.5, 0.5, 0.5, 0.5])
                c_t1.markdown(
                    f"**{html.escape(nom_i)}**<br><span style='color:#a1a1aa;font-size:0.8rem'>{cant_i} × ${p_u:,.0f} = **${sub_i:,.0f}**</span>",
                    unsafe_allow_html=True,
                )
                if c_t2.button("−", key=f"tkt_dec_{nom_i}", use_container_width=True):
                    if cant_i <= 1:
                        st.session_state["mostrador_ticket"].pop(nom_i, None)
                    else:
                        st.session_state["mostrador_ticket"][nom_i]["cantidad"] = cant_i - 1
                    st.session_state["mostrador_sync_total"] = True
                    st.rerun()
                c_t3.markdown(f"<div style='text-align:center;padding-top:6px;font-weight:700'>{cant_i}</div>", unsafe_allow_html=True)
                if c_t4.button("＋", key=f"tkt_inc_{nom_i}", disabled=(st_max > 0 and cant_i >= st_max), use_container_width=True):
                    st.session_state["mostrador_ticket"][nom_i]["cantidad"] = cant_i + 1
                    st.session_state["mostrador_sync_total"] = True
                    st.rerun()
                if c_t5.button("🗑️", key=f"tkt_del_{nom_i}", use_container_width=True):
                    st.session_state["mostrador_ticket"].pop(nom_i, None)
                    st.session_state["mostrador_sync_total"] = True
                    st.rerun()

            st.markdown("---")

            if st.session_state.get("mostrador_sync_total", False) or "mostrador_total_cobrar" not in st.session_state:
                st.session_state["mostrador_total_cobrar"] = float(subtotal_lista)
                st.session_state["mostrador_sync_total"] = False

            col_tot1, col_tot2 = st.columns(2)
            col_tot1.metric("Subtotal Lista", f"${subtotal_lista:,.0f}", f"{total_unidades} envases")
            with col_tot2:
                total_cobrar = st.number_input(
                    "Total Real a Cobrar ($)",
                    min_value=0.0,
                    step=500.0,
                    key="mostrador_total_cobrar",
                    help="Podés modificar este total si aplicás un combo/promo navideña o descuento manual.",
                )

            diff_promo = subtotal_lista - float(total_cobrar)
            if abs(diff_promo) >= 1.0:
                if diff_promo > 0:
                    pct_off = (diff_promo / subtotal_lista * 100.0) if subtotal_lista > 0 else 0.0
                    st.caption(f"🏷️ Promo / Descuento aplicado: **-${diff_promo:,.0f}** (`{pct_off:.1f}% OFF`) — se prorratea en la ganancia.")
                else:
                    st.caption(f"➕ Recargo aplicado: **+${abs(diff_promo):,.0f}**")

            clientes_db = sorted([str(x).strip() for x in df_c["Nombre"].dropna().unique() if str(x).strip()]) if not df_c.empty else []
            opts_clientes = ["Mostrador", "Feria"] + [c for c in clientes_db if c not in ("Mostrador", "Feria")]
            c_cli, c_pag = st.columns(2)
            cliente_sel = c_cli.selectbox("Cliente", options=opts_clientes, key="mos_cliente_sel")
            pago_sel = c_pag.selectbox(
                "Medio de Pago",
                options=["Efectivo", "Transferencia / QR", "Tarjeta Débito", "Tarjeta Crédito", "Cuenta Corriente"],
                key="mos_pago_sel",
            )

            c_act1, c_act2 = st.columns([2.2, 1.0])
            with c_act1:
                if st.button(
                    f"✅ COBRAR (${float(total_cobrar):,.0f})",
                    key="mos_btn_cobrar",
                    type="primary",
                    use_container_width=True,
                ):
                    _ejecutar_venta_ticket(items_lista, float(total_cobrar), cliente_sel, pago_sel)
            with c_act2:
                if st.button("🧹 Vaciar", key="mos_btn_vaciar", use_container_width=True):
                    st.session_state["mostrador_ticket"] = {}
                    st.session_state.pop("mostrador_total_cobrar", None)
                    st.rerun()


if __name__ == "__main__":
    render_mostrador_tab()
