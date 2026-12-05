
# views/produccion.py
import os
import re
import streamlit as st
import pandas as pd
import uuid
from datetime import datetime
from modules.data_manager import get_df, save_data, calcular_stock_actual, consumir_stock_fifo, auto_generar_codigo
from modules.conversions import convertir_a_base
from modules.etiquetas_png import generar_etiqueta_lote_png
from modules.vademecum import (
    CATEGORY_META,
    STATUS_META,
    cargar_fichas_vademecum,
    cruzar_formula_con_stock,
    generar_hoja_cocina_pdf,
    generar_vademecum_html,
    get_vademecum_docs_dir,
    guardar_docx_vademecum,
    vincular_receta_erp,
)

# OBSOLETO: Esta función ya no se usa. La nueva lógica permite input manual del gramaje.
# Se mantiene comentada por referencia histórica.
# 
# def detectar_envases_receta(rid, df_rd, factor, base_g):
#     """
#     Detecta el envase principal en una receta.
#     Prioriza ingredientes con 'envase' o 'frasco' pero ignora 'etiqueta'.
#     """
#     detalles = df_rd[df_rd["Id_Receta"] == rid]
#     
#     # 1. Prioridad: Que diga 'envase' o 'frasco' y NO diga 'etiqueta'
#     for _, row in detalles.iterrows():
#         ing = str(row["Ingrediente"]).lower()
#         uni = str(row["Unidad_Consumo"]).lower()
#         if ("envase" in ing or "frasco" in ing) and "etiqueta" not in ing and uni == "unidades":
#             cant = row["Cantidad"] * factor
#             return round(cant, 0), round((base_g * factor) / cant, 2) if cant > 0 else 0
#             
#     # 2. Prioridad: Cualquier ingrediente en 'unidades' que no sea etiqueta
#     for _, row in detalles.iterrows():
#         ing = str(row["Ingrediente"]).lower()
#         uni = str(row["Unidad_Consumo"]).lower()
#         if uni == "unidades" and "etiqueta" not in ing:
#             cant = row["Cantidad"] * factor
#             return round(cant, 0), round((base_g * factor) / cant, 2) if cant > 0 else 0
#
#     return 0, 0



def render_produccion_tab():
    tab_lote, tab_vademecum = st.tabs([
        "🛒 Armar Lote y Descontar Stock",
        "📖 Vademécum & Hoja de Cocina",
    ])
    with tab_lote:
        _render_armar_lote()
    with tab_vademecum:
        _render_vademecum_subtab()


def _render_armar_lote():
    st.subheader("🛒 Carrito de Producción: Requerimientos Consolidados y Costeo Real")
    
    df_r = get_df("recetas")
    df_rd = get_df("recetas_det")
    df_i = get_df("ingredientes")
    df_sl = get_df("stock_log")
    
    # Se calcula el stock actual para obtener el CPP
    df_stock_data = calcular_stock_actual(df_sl, df_i)
    cpp_map = df_stock_data.set_index("Ingrediente")["Costo_Ponderado"].to_dict()

    if df_r.empty:
        st.warning("Cree recetas en la pestaña 2 para usar la calculadora.")
    else:
        
        with st.expander("🖨️ Generar e Imprimir Etiqueta PNG para Inkjet", expanded=False):
            st.markdown("#### Generador de Etiquetas Adhesivas de Lote")
            
            recetas_nombres = df_r['Nombre'].tolist() if not df_r.empty else []
            prod_sel = st.selectbox("Seleccionar Producto / Blend / Té", options=["-- Seleccionar Producto --"] + recetas_nombres, key="prod_sel_etiqueta")
            
            lote_sugerido = f"L SLCH-{datetime.now().strftime('%d%m%y')}"
            if prod_sel and prod_sel != "-- Seleccionar Producto --":
                cod_pref = auto_generar_codigo(prod_sel)
                lote_sugerido = f"{cod_pref}-{datetime.now().strftime('%d%m%y')}"

            col_e1, col_e2 = st.columns(2)
            with col_e1:
                p_rne = st.text_input("RNE / RNPA", value="RNE: 04006325 - RNPA E/T.", key="prod_rne_inp")
                p_lote = st.text_input("Código de Lote (Editable)", value=lote_sugerido, key=f"prod_lote_inp_{prod_sel}")
            with col_e2:
                p_elab = st.text_input("Fecha Elaboración", value=datetime.now().strftime("%m/%Y"), key="prod_elab_inp")
                # Vencimiento dinámico: mes/año de elaboración + 12 meses
                try:
                    elab_parts = p_elab.split("/")
                    elab_mes, elab_anio = int(elab_parts[0]), int(elab_parts[1])
                    vto_mes = elab_mes + 12
                    vto_anio = elab_anio
                    while vto_mes > 12:
                        vto_mes -= 12
                        vto_anio += 1
                    vto_default = f"{vto_mes:02d}/{vto_anio}"
                except:
                    vto_default = datetime.now().strftime("%m/%Y")
                p_vto = st.text_input("Fecha Vencimiento", value=vto_default, key="prod_vto_inp")
            
            png_data = generar_etiqueta_lote_png(p_rne, p_lote, p_elab, p_vto)
            st.image(png_data, caption=f"Vista previa para Inkjet - {p_lote}", width=380)
            st.download_button(
                label="🖼️ Descargar Etiqueta PNG (Para Impresora Inkjet)",
                data=png_data,
                file_name=f"etiqueta_{p_lote.replace(' ', '_')}.png",
                mime="image/png",
                use_container_width=True,
                key=f"btn_dl_etiqueta_png_{prod_sel}"
            )

        st.markdown("### Ingrese la Cantidad (kg) deseada para cada producto:")
        
        df_carrito = df_r.copy()
        df_carrito['Producir (kg)'] = 0.0
        
        edited_carrito = st.data_editor(
            df_carrito[['Nombre', 'Producir (kg)']],
            column_config={
                "Nombre": st.column_config.TextColumn(width="large"),
                "Producir (kg)": st.column_config.NumberColumn(min_value=0.0, default=0.0, step=1.0, width="small") 
            },
            key="carrito_produccion",
            hide_index=True,
            use_container_width=True
        )
        
        st.session_state['edited_carrito'] = edited_carrito

        if st.button("Calcular Requerimientos Consolidados", key="btn_calcular_req", type="primary"):
            st.session_state['ver_requerimientos'] = True
            # Inicializar los datos de fraccionamiento detectados
            st.session_state['fraccionamiento_manual'] = {}
            
        if st.session_state.get('ver_requerimientos', False):
            # Obtener datos del carrito
            recetas_a_producir = edited_carrito[edited_carrito['Producir (kg)'] > 0]
            
            if recetas_a_producir.empty:
                st.warning("Debe ingresar una cantidad a producir (kg) en al menos una receta.")
                st.session_state['ver_requerimientos'] = False
            else:
                requerimientos_consolidados = {}
                error_inconsistencia = False
                requerimientos_por_receta = {}

                for _, receta_row in recetas_a_producir.iterrows():
                    nombre_receta = receta_row['Nombre']
                    prod_kilos = receta_row['Producir (kg)']
                    
                    match_r = df_r[df_r["Nombre"] == nombre_receta]
                    if match_r.empty:
                        st.error(f"No se encontró la receta '{nombre_receta}'.")
                        error_inconsistencia = True; break
                    r_data = match_r.iloc[0]
                    rid = r_data["Id"]
                    base_g = r_data["Base_g"]
                    target_g = prod_kilos * 1000.0
                    factor = target_g / base_g if base_g > 0 else 0
                    
                    if factor == 0:
                        st.error(f"Error en Receta '{nombre_receta}': Base de la fórmula no puede ser cero.")
                        error_inconsistencia = True; break
                        
                    detalles_base = df_rd[df_rd["Id_Receta"] == rid]
                    costo_total_receta = 0
                    
                    for _, req in detalles_base.iterrows():
                        ingrediente = req["Ingrediente"]
                        unidad_receta = str(req["Unidad_Consumo"]).lower().strip()
                        if unidad_receta == 'nan':
                             st.error(f"Error de Unidad: El ingrediente '{ingrediente}' en '{nombre_receta}' tiene una unidad de consumo no definida.")
                             error_inconsistencia = True; break
                        
                        # FILTRO: Excluir packaging (unidades) de la tabla de requerimientos
                        # Los envases/etiquetas se gestionan en la sección de fraccionamiento
                        if unidad_receta == 'unidades':
                            continue  # Skip packaging items

                        cant_req = req["Cantidad"] * factor
                        cant_base_suma = convertir_a_base(cant_req, unidad_receta)
                        costo_unit_cpp = cpp_map.get(ingrediente, 0.0)
                        costo_item = cant_base_suma * costo_unit_cpp
                        costo_total_receta += costo_item
                        
                        # Acumulación Consolidada (solo ingredientes consumibles)
                        if ingrediente not in requerimientos_consolidados:
                            requerimientos_consolidados[ingrediente] = {
                                'Cantidad Requerida': cant_req,
                                'Unidad': unidad_receta,
                                'Cantidad_BASE_SUMA': cant_base_suma,
                                'Costo Estimado Total (CPP)': costo_item
                            }
                        else:
                            requerimientos_consolidados[ingrediente]['Cantidad Requerida'] += cant_req
                            requerimientos_consolidados[ingrediente]['Cantidad_BASE_SUMA'] += cant_base_suma
                            requerimientos_consolidados[ingrediente]['Costo Estimado Total (CPP)'] += costo_item
                    
                    
                    # Inicializar fraccionamiento con default si es primera vez
                    if nombre_receta not in st.session_state['fraccionamiento_manual']:
                        st.session_state['fraccionamiento_manual'][nombre_receta] = {
                            'Cantidad': 0,  # Se calculará automáticamente en la UI
                            'Gramaje': 100.0  # Default: 100g por envase
                        }


                    # Obtener código con fallback automático si está vacío o es nan
                    codigo_r = r_data.get('Codigo', "")
                    if pd.isna(codigo_r) or str(codigo_r).strip() == "" or str(codigo_r).lower() == "nan":
                        codigo_r = auto_generar_codigo(nombre_receta)

                    requerimientos_por_receta[nombre_receta] = {
                        'Id_Receta': rid,
                        'Kilos_Producidos': prod_kilos,
                        'Costo_Total_MateriaPrima': costo_total_receta,
                        'Lote': f"{codigo_r}-{datetime.now().strftime('%y%m%d')}"
                    }

                if not error_inconsistencia:
                    st.markdown("---")
                    st.success("✅ Cálculo de Requerimientos")
                    
                    df_final = pd.DataFrame.from_dict(requerimientos_consolidados, orient='index').reset_index().rename(columns={'index': 'Ingrediente'})
                    unidad_base_map = df_i.set_index("Nombre")["Unidad_Base"].to_dict()
                    df_final["Unidad_Base_Stock"] = df_final["Ingrediente"].map(unidad_base_map)
                    df_final["CPP_Unitario"] = df_final["Ingrediente"].map(cpp_map)

                    costo_total_final = df_final["Costo Estimado Total (CPP)"].sum()
                    st.metric("Costo Total Materia Prima", f"${costo_total_final:,.2f}")
                    
                    st.dataframe(df_final[['Ingrediente', 'Cantidad_BASE_SUMA', 'Unidad_Base_Stock', 'CPP_Unitario', 'Costo Estimado Total (CPP)']], use_container_width=True)
                        
                    st.markdown("---")
                    st.markdown("### 📦 Fraccionamiento y Envasado")
                    st.info("Elegí el gramaje por envase. El sistema calculará automáticamente cuántos envases necesitás.")
                    
                    # Mostrar editores para cada producto en la corrida
                    for producto in requerimientos_por_receta.keys():
                        kilos_producidos = requerimientos_por_receta[producto]['Kilos_Producidos']
                        total_gramos = kilos_producidos * 1000
                        
                        # Obtener datos previos o detectar automáticamente como default
                        data_frac = st.session_state['fraccionamiento_manual'].get(producto, {'Cantidad': 0, 'Gramaje': 0})
                        gramaje_default = data_frac['Gramaje'] if data_frac['Gramaje'] > 0 else 100.0
                        
                        st.markdown(f"**{producto}** — {kilos_producidos} kg a producir")
                        col_g, col_calc, col_info = st.columns([1, 1, 2])
                        
                        # INPUT: Usuario elige el gramaje por envase
                        gramaje = col_g.number_input(
                            f"Gramaje/envase (g)", 
                            value=float(gramaje_default),
                            min_value=1.0,
                            step=10.0,
                            key=f"inp_gramaje_{producto}"
                        )
                        
                        # CÁLCULO: Envases necesarios (automático)
                        envases_necesarios = round(total_gramos / gramaje) if gramaje > 0 else 0
                        col_calc.metric("Envases necesarios", f"{envases_necesarios} unidades")
                        
                        # INFO: Mostrar el cálculo
                        col_info.caption(f"Cálculo: {total_gramos:.0f}g ÷ {gramaje:.0f}g/envase = {envases_necesarios} envases")
                        
                        # GUARDAR para el registro del lote
                        st.session_state['fraccionamiento_manual'][producto] = {
                            'Cantidad': envases_necesarios,
                            'Gramaje': gramaje
                        }

                    st.markdown("---")
                    
                    # FIX BUG #6: Verificar stock antes de producir (aviso, no bloqueo)
                    stock_actual_map = df_stock_data.set_index("Ingrediente")["Stock_Actual"].to_dict()
                    ingredientes_faltantes = []
                    for ing, datos in requerimientos_consolidados.items():
                        stock_disponible = stock_actual_map.get(ing, 0.0)
                        cantidad_necesaria = datos["Cantidad_BASE_SUMA"]
                        if cantidad_necesaria > stock_disponible:
                            faltante = cantidad_necesaria - stock_disponible
                            unidad = datos.get("Unidad", "g")
                            ingredientes_faltantes.append(
                                f"- **{ing}**: Necesitás {cantidad_necesaria:,.3f}, tenés {stock_disponible:,.3f} (faltan {faltante:,.3f})"
                            )
                    
                    if ingredientes_faltantes:
                        st.warning(
                            "⚠️ **Aviso:** Los siguientes ingredientes no tienen stock suficiente registrado. "
                            "¿Olvidaste cargar una compra?\n\n" + "\n".join(ingredientes_faltantes) +
                            "\n\n*Podés producir igual, pero recordá cargar la compra después para que el stock y la trazabilidad queden bien.*"
                        )
                    
                    if st.button("🚀 CONFIRMAR Y REGISTRAR PRODUCCIÓN", key="btn_descargar", type="primary"):
                        df_sl_current = load_data("stock_log")
                        df_lp_current = load_data("lotes_produccion")
                        df_traz_current = load_data("lotes_produccion_det")
                        
                        nuevos_descargos = []
                        nuevos_lotes = []
                        nuevas_trazas = []
                        
                        for producto, data in requerimientos_por_receta.items():
                            lote_p = data['Lote']
                            
                            # 1. Registro del Lote (usando datos de fraccionamiento revisados)
                            frac = st.session_state['fraccionamiento_manual'].get(producto, {'Cantidad': 0, 'Gramaje': 0})
                            
                            nuevos_lotes.append({
                                "Lote_Produccion": lote_p,
                                "Id_Receta": data['Id_Receta'],
                                "Producto": producto,
                                "Kilos_Producidos": data['Kilos_Producidos'],
                                "Cantidad_Envases": frac['Cantidad'],
                                "Gramaje_Por_Envase": frac['Gramaje'],
                                "Costo_Total_MateriaPrima": data['Costo_Total_MateriaPrima'],
                                "Costo_Unitario_KG": data['Costo_Total_MateriaPrima'] / data['Kilos_Producidos'] if data['Kilos_Producidos'] > 0 else 0,
                                "Fecha_Produccion": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            })

                            # 2. Descargos e Insumos (Trazabilidad)
                            p_match = df_r[df_r["Nombre"] == producto]
                            if p_match.empty:
                                st.error(f"Error crítico: No se encontró la receta para '{producto}'.")
                                continue
                            r_data = p_match.iloc[0]
                            factor_p = (data['Kilos_Producidos'] * 1000) / r_data["Base_g"] if r_data["Base_g"] > 0 else 1
                            detalles_p = df_rd[df_rd["Id_Receta"] == data['Id_Receta']]
                            
                            for _, req_p in detalles_p.iterrows():
                                ing = req_p["Ingrediente"]
                                cant_base = convertir_a_base(req_p["Cantidad"] * factor_p, str(req_p["Unidad_Consumo"]).lower())
                                
                                # FIFO y Trazabilidad
                                lotes_fifo = consumir_stock_fifo(ing, cant_base, df_sl_current)
                                for l_u in lotes_fifo:
                                    nuevas_trazas.append({
                                        "Lote_Produccion": lote_p,
                                        "Ingrediente": ing,
                                        "Cantidad_Usada": l_u['Cantidad_Usada'],
                                        "Unidad_Base": l_u['Unidad_Base'],
                                        "Lote_Proveedor": l_u['Lote_Proveedor'],
                                        "Fecha_Vencimiento": l_u['Fecha_Vencimiento']
                                    })
                                
                                # Registro en Log (Salida)
                                nuevos_descargos.append({
                                    "UUID": str(uuid.uuid4()),
                                    "Ingrediente": ing,
                                    "Cantidad": -cant_base,
                                    "Unidad_Base": unidad_base_map.get(ing, "kg"),
                                    "Tipo_Movimiento": "SALIDA",
                                    "Costo_Real": cpp_map.get(ing, 0.0),
                                    "Lote_Proveedor": lote_p,
                                    "Fecha_Movimiento": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                                })

                        # GUARDAR TODO
                        if nuevos_lotes:
                            save_data("lotes_produccion", pd.concat([df_lp_current, pd.DataFrame(nuevos_lotes)], ignore_index=True))
                        if nuevos_descargos:
                            save_data("stock_log", pd.concat([df_sl_current, pd.DataFrame(nuevos_descargos)], ignore_index=True))
                        if nuevas_trazas:
                            save_data("lotes_produccion_det", pd.concat([df_traz_current, pd.DataFrame(nuevas_trazas)], ignore_index=True))
                        
                        st.balloons()
                        st.success("✅ Producción registrada y stock actualizado.")
                        st.session_state['ver_requerimientos'] = False
                        if 'fraccionamiento_manual' in st.session_state: del st.session_state['fraccionamiento_manual']
                        st.rerun()


def _obtener_fichas_vademecum_cached(forzar_recarga=False):
    """Mantiene las fichas parseadas en session_state para agilizar la navegación."""
    if forzar_recarga or "vad_fichas_cache" not in st.session_state:
        st.session_state["vad_fichas_cache"] = cargar_fichas_vademecum()
    return st.session_state["vad_fichas_cache"]


def _formatear_estado_stock_mp(row):
    """Devuelve etiqueta legible de disponibilidad de Materia Prima para la tabla."""
    est = row.get("estado", "sin_vincular")
    unit = row.get("unit", "g")
    if est == "ok":
        return f"✅ OK ({row['stock_disp']:,.0f} {unit})"
    if est == "justo":
        return f"⚠️ Justo ({row['stock_disp']:,.0f} {unit})"
    if est == "faltante":
        return f"❌ Falta {row['faltante']:,.0f} {unit} (hay {row['stock_disp']:,.0f})"
    return "ℹ️ Sin cruce directo MP"


def _render_vademecum_subtab():
    """Subsolapa del Vademécum Privado: buscador, escalador, cruce de stock, POE y Hoja A4."""
    st.subheader("📖 Vademécum Privado & Hoja de Cocina (POE)")

    col_top1, col_top2 = st.columns([4, 1])
    with col_top1:
        st.caption("Recetario técnico de autor confidencial con escalado en gramos, chequeo de Materia Prima e impresión para mesada.")
    with col_top2:
        if st.button("🔄 Recargar Fichas", key="vad_btn_reload", use_container_width=True):
            _obtener_fichas_vademecum_cached(forzar_recarga=True)
            st.rerun()

    fichas = _obtener_fichas_vademecum_cached()

    # Subida segura de fichas .docx al almacenamiento privado
    with st.expander("📤 Cargar o actualizar Ficha Técnica (.docx)", expanded=False):
        st.caption(f"Carpeta privada del servidor: `{get_vademecum_docs_dir()}` (no se sube a GitHub).")
        uploaded_docx = st.file_uploader(
            "Seleccioná un archivo .docx de ficha técnica",
            type=["docx"],
            key="vad_uploader_docx",
        )
        if uploaded_docx is not None and st.button("💾 Guardar ficha en el Vademécum", key="vad_btn_save_docx", type="primary"):
            try:
                saved = guardar_docx_vademecum(uploaded_docx)
                _obtener_fichas_vademecum_cached(forzar_recarga=True)
                st.success(f"Ficha guardada correctamente: {os.path.basename(saved)}")
                st.rerun()
            except Exception as err:
                st.error(f"No se pudo guardar el archivo: {err}")

    if not fichas:
        st.warning("No se encontraron fichas técnicas (.docx) en el directorio privado del servidor.")
        return

    df_r = get_df("recetas")
    df_i = get_df("ingredientes")
    df_sl = get_df("stock_log")
    df_stock = calcular_stock_actual(df_sl, df_i)

    # Enriquecer con vinculación en vivo contra RojoMalbec DB
    fichas_meta = {f["id"]: vincular_receta_erp(f, df_r) for f in fichas}

    # Filtros de categoría, estado y texto
    opciones_cat = {
        "Todas": "all",
        "🧂 Sales": "sales",
        "🌿 Blends": "blends",
        "🌶️ Pimientas": "pimientas",
        "🍵 Tés": "tes",
        "📝 Solo Ficha / Sin alta ERP": "solo_ficha",
        "🗄️ Archivadas": "archivada",
    }
    col_f1, col_f2 = st.columns([2, 2])
    with col_f1:
        cat_label = st.selectbox("Filtrar por Línea / Estado", list(opciones_cat.keys()), key="vad_filtro_cat")
    with col_f2:
        query = st.text_input("Buscar receta o ingrediente", placeholder="Ej: Malbec, Pistacho, Cardamomo...", key="vad_busqueda").strip().lower()

    cat_code = opciones_cat[cat_label]
    filtradas = []
    for f in fichas:
        meta = fichas_meta[f["id"]]
        estado = meta["estado_key"]
        if cat_code == "solo_ficha" and estado != "solo_ficha":
            continue
        elif cat_code == "archivada" and estado != "archivada":
            continue
        elif cat_code in CATEGORY_META:
            if f["category"] != cat_code or estado == "archivada":
                continue

        if query:
            texto_ing = " ".join(x.get("name", "") for x in f.get("formula", [])).lower()
            haystack = f"{f['name']} {f.get('tagline', '')} {texto_ing}".lower()
            if query not in haystack:
                continue
        filtradas.append(f)

    if not filtradas:
        st.info("No hay fichas que coincidan con ese filtro.")
        return

    # Botón global de exportación offline al celular
    col_sel, col_html = st.columns([3, 1])
    with col_sel:
        etiquetas_sel = []
        id_por_etiqueta = {}
        for f in filtradas:
            cat_info = CATEGORY_META.get(f["category"], {"emoji": "🧪"})
            meta = fichas_meta[f["id"]]
            suf = f" [{meta['estado_label']}]" if meta["estado_key"] != "activa" else ""
            etq = f"{cat_info['emoji']} {f['name']}{suf}"
            etiquetas_sel.append(etq)
            id_por_etiqueta[etq] = f["id"]

        sel_etq = st.selectbox(
            f"Seleccionar Ficha Técnica ({len(filtradas)} disponibles)",
            options=etiquetas_sel,
            key="vad_sel_ficha",
        )
    with col_html:
        st.markdown("<div style='height: 27px'></div>", unsafe_allow_html=True)
        html_offline = generar_vademecum_html(fichas)
        st.download_button(
            label="📱 Vademécum Offline (.html)",
            data=html_offline.encode("utf-8"),
            file_name="vademecum_privado.html",
            mime="text/html",
            use_container_width=True,
            key="vad_btn_dl_html",
        )

    ficha_id_sel = id_por_etiqueta[sel_etq]
    ficha = next(f for f in filtradas if f["id"] == ficha_id_sel)
    meta = fichas_meta[ficha["id"]]

    # Tarjeta de encabezado técnico
    st.markdown("---")
    cat_info = CATEGORY_META.get(ficha["category"], {"label": "Blends", "emoji": "🧪"})
    col_h1, col_h2, col_h3 = st.columns([3, 1, 1])
    with col_h1:
        st.markdown(f"### {cat_info['emoji']} {ficha['name']}")
        if ficha.get("tagline"):
            st.caption(ficha["tagline"])
        if ficha.get("botanicals"):
            st.caption(f"🌿 {ficha['botanicals']}")
    with col_h2:
        if meta["estado_key"] == "activa":
            st.success(f"✅ {meta['estado_label']}")
        elif meta["estado_key"] == "solo_ficha":
            st.warning(f"📝 {meta['estado_label']}")
        else:
            st.error(f"🗄️ {meta['estado_label']}")
        if meta.get("codigo"):
            st.caption(f"Código ERP: `{meta['codigo']}`")
    with col_h3:
        st.metric("Base Ficha", f"{ficha.get('batch_size', 1000.0):,.0f} g")
        if ficha.get("mod_date"):
            st.caption(f"Act.: {ficha['mod_date']}")

    if ficha.get("allergens"):
        st.warning(f"⚠️ **Alérgenos / Declaración:** {ficha['allergens']}")

    # Escalador de tamaño de lote
    key_target = f"vad_target_g_{ficha['id']}"
    if key_target not in st.session_state:
        st.session_state[key_target] = float(ficha.get("batch_size") or 1000.0)

    st.markdown("#### ⚖️ Escalador de Lote y Cruce de Stock (MP)")
    presets = [("100 g", 100.0), ("250 g", 250.0), ("500 g", 500.0), ("1 kg", 1000.0), ("2 kg", 2000.0), ("5 kg", 5000.0)]
    cols_p = st.columns(len(presets) + 1)
    for idx_p, (lbl_p, val_p) in enumerate(presets):
        tipo_btn = "primary" if abs(st.session_state[key_target] - val_p) < 0.1 else "secondary"
        if cols_p[idx_p].button(lbl_p, key=f"vad_pre_{ficha['id']}_{int(val_p)}", type=tipo_btn, use_container_width=True):
            st.session_state[key_target] = val_p
            st.rerun()

    with cols_p[-1]:
        target_g = st.number_input(
            "Gramos lote (g)",
            min_value=10.0,
            step=50.0,
            key=key_target,
            label_visibility="collapsed",
        )

    gramaje_v = meta.get("gramaje_venta", 0.0) or 0.0
    env_txt = f" · Rinde aprox. **{round(target_g / gramaje_v)} frascos** de **{gramaje_v:.0f} g**" if gramaje_v > 0 else ""
    st.markdown(f"**Lote seleccionado:** `{target_g:,.0f} g` (`{target_g / 1000.0:.2f} kg`){env_txt}")

    # Calcular cruce contra Stock MP actual
    filas_cruce = cruzar_formula_con_stock(ficha.get("formula", []), ficha.get("batch_size", 1000.0), target_g, df_stock)
    ings_solo = [r for r in filas_cruce if r.get("type") == "ingredient"]
    faltantes = [r for r in ings_solo if r.get("estado") == "faltante"]
    justos = [r for r in ings_solo if r.get("estado") == "justo"]

    if ings_solo:
        if faltantes:
            st.error(f"❌ Faltante en Stock MP para este lote ({len(faltantes)} ingrediente/s): " + ", ".join(r["name"] for r in faltantes))
        elif justos:
            st.warning(f"⚠️ Stock justo en {len(justos)} ingrediente/s. Conviene revisar antes de empezar.")
        elif any(r.get("estado") == "ok" for r in ings_solo):
            st.success("✅ Materia prima disponible verificada en RojoMalbec DB para los ingredientes vinculados.")

        tabla_ui = []
        for r in filas_cruce:
            if r.get("type") == "divider":
                tabla_ui.append({
                    "Ingrediente (Ficha Técnica)": f"── {r['name']} ──",
                    "Función": "",
                    "%": None,
                    "Peso Lote": "",
                    "Materia Prima ERP": "",
                    "Stock Disponible": "",
                })
                continue
            peso = float(r.get("qty", 0.0))
            unit = r.get("unit", "g")
            peso_str = f"{peso:,.1f} {unit}" if peso < 10 else (f"{peso:,.0f} {unit}" if abs(peso - round(peso)) < 0.05 else f"{peso:,.1f} {unit}")
            tabla_ui.append({
                "Ingrediente (Ficha Técnica)": r["name"],
                "Función": r.get("func") or "-",
                "%": round(float(r.get("pct", 0.0)), 2),
                "Peso Lote": peso_str,
                "Materia Prima ERP": r.get("mp_erp") or "-",
                "Stock Disponible": _formatear_estado_stock_mp(r),
            })

        st.dataframe(pd.DataFrame(tabla_ui), use_container_width=True, hide_index=True)

        # Checklist de mesada para tablet/celular + descargas PDF
        col_btn1, col_btn2 = st.columns([2, 2])
        with col_btn1:
            try:
                pdf_bytes = generar_hoja_cocina_pdf(ficha, target_g, filas_cruce, meta_erp=meta)
                nom_pdf = re.sub(r"[^A-Za-z0-9_-]", "_", ficha["id"])
                st.download_button(
                    label=f"📄 Descargar Hoja de Cocina A4 ({target_g:,.0f} g)",
                    data=pdf_bytes,
                    file_name=f"Hoja_Cocina_{nom_pdf}_{int(target_g)}g.pdf",
                    mime="application/pdf",
                    type="primary",
                    use_container_width=True,
                    key=f"vad_btn_pdf_{ficha['id']}",
                )
            except Exception as err_pdf:
                st.error(f"Error generando PDF: {err_pdf}")

        with col_btn2:
            if st.button("🧹 Limpiar tildes de esta ficha", key=f"vad_reset_chk_{ficha['id']}", use_container_width=True):
                for idx_r in range(len(filas_cruce)):
                    st.session_state.pop(f"vad_chk_{ficha['id']}_{idx_r}", None)
                for idx_s in range(len(ficha.get("sections", []))):
                    for idx_c in range(80):
                        st.session_state.pop(f"vad_step_{ficha['id']}_{idx_s}_{idx_c}", None)
                st.rerun()

        with st.expander("☑️ Checklist interactivo de pesaje en pantalla", expanded=False):
            for idx_r, r in enumerate(filas_cruce):
                if r.get("type") == "divider":
                    st.markdown(f"**{r['name']}**")
                    continue
                peso = float(r.get("qty", 0.0))
                unit = r.get("unit", "g")
                st.checkbox(
                    f"**{r['name']}** — `{peso:,.1f} {unit}` ({r.get('pct', 0.0):.1f}%)",
                    key=f"vad_chk_{ficha['id']}_{idx_r}",
                )

    # Secciones POE y Notas Técnicas
    secciones = ficha.get("sections", [])
    if secciones:
        st.markdown("#### 📋 Procedimiento Operativo (POE) y Especificaciones")
        for idx_s, sec in enumerate(secciones):
            titulo_s = sec.get("title", f"Sección {idx_s + 1}")
            expandir_por_defecto = any(k in titulo_s.upper() for k in ["MÉTODO", "METODO", "ELABORACIÓN", "ELABORACION", "PROCESO", "PROCEDIMIENTO", "PASO"])
            with st.expander(titulo_s, expanded=expandir_por_defecto):
                for idx_c, item in enumerate(sec.get("content", [])):
                    if item.get("type") == "p":
                        txt = item.get("text", "")
                        if re.match(r"^(PASO|\d+[.)])", txt.strip().upper()):
                            st.checkbox(txt, key=f"vad_step_{ficha['id']}_{idx_s}_{idx_c}")
                        else:
                            st.markdown(txt)
                    elif item.get("type") == "table":
                        tbl = item.get("data") or []
                        if tbl:
                            if len(tbl) > 1 and len(set(len(r) for r in tbl)) == 1:
                                df_sec = pd.DataFrame(tbl[1:], columns=tbl[0])
                                st.dataframe(df_sec, use_container_width=True, hide_index=True)
                            else:
                                st.table(tbl)
