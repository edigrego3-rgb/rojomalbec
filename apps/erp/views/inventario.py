
# views/inventario.py
from datetime import datetime
import streamlit as st
import pandas as pd
from modules.data_manager import (
    get_df,
    save_data,
    load_data,
    append_data,
    calcular_lotes_terminados_disponibles,
    descontar_ventas_fifo_lotes,
)
from modules.control_stock_visual import (
    construir_tabla_control_stock,
    construir_tabla_nivelacion,
    construir_filas_lotes_ajuste,
    parsear_csv_conteo_celular,
    generar_excel_control_stock,
    generar_html_celular_control_stock,
    generar_pdf_control_stock,
)


def _render_nivelacion_stock(df_ctrl, df_r):
    """Permite cargar el conteo físico (CSV celular o edición directa) y nivelar el Stock ERP."""
    st.markdown("### 🔄 Nivelar Stock con ERP (Ventas de Feria, Regalos y Descartes)")
    st.caption(
        "Subí el CSV descargado desde tu celular —o cargá directo **Env. Armados** y **Granel (g)**— "
        "para que la ERP sume frascos + granel en gramos y registre ventas de feria, regalos o descartes."
    )

    c_up, c_clr = st.columns([3, 1])
    up_csv = c_up.file_uploader(
        "📱 Subir CSV del conteo del celular (opcional)",
        type=["csv"],
        key="inv_up_csv_conteo",
    )

    if up_csv is not None:
        sig = f"{up_csv.name}:{up_csv.size}"
        if sig != st.session_state.get("ctrl_csv_sig") and sig != st.session_state.get("ctrl_csv_cleared"):
            conteos, cant, err = parsear_csv_conteo_celular(up_csv.getvalue(), df_ctrl)
            if err:
                st.error(err)
            else:
                st.session_state["ctrl_conteos_csv"] = conteos
                st.session_state["ctrl_csv_sig"] = sig
                st.session_state["ctrl_csv_cleared"] = None
                st.session_state["ctrl_niv_ver"] = st.session_state.get("ctrl_niv_ver", 0) + 1

    conteos_csv = st.session_state.get("ctrl_conteos_csv") or {}
    if conteos_csv:
        st.success(f"📱 CSV activo: se cargaron **{len(conteos_csv)}** productos contados desde el celular. Revisalos en la tabla.")
        if c_clr.button("🧹 Limpiar CSV", key="inv_btn_clear_csv", use_container_width=True):
            st.session_state["ctrl_csv_cleared"] = st.session_state.get("ctrl_csv_sig")
            st.session_state["ctrl_csv_sig"] = None
            st.session_state["ctrl_conteos_csv"] = {}
            st.session_state["ctrl_niv_ver"] = st.session_state.get("ctrl_niv_ver", 0) + 1
            st.rerun()

    niv_ver = st.session_state.get("ctrl_niv_ver", 0)
    df_niv_base = construir_tabla_nivelacion(df_ctrl, conteos_csv)
    if df_niv_base.empty:
        return

    meta_por_id = {str(r["Id_Receta"]): r for _, r in df_niv_base.iterrows()}

    st.markdown("**Paso 1 — Revisá o cargá los Envases Armados y el Granel neto en gramos (g):**")
    df_niv_view = df_niv_base.set_index("Id_Receta")[
        ["Familia", "Producto", "Gramaje_g", "Stock_ERP", "Envases_Armados", "Granel_g", "Origen"]
    ]
    df_conteo_edit = st.data_editor(
        df_niv_view,
        use_container_width=True,
        height=340,
        disabled=["Familia", "Producto", "Gramaje_g", "Stock_ERP", "Origen"],
        column_config={
            "Familia": "Familia",
            "Producto": "Producto",
            "Gramaje_g": st.column_config.NumberColumn("Envase", format="%d g"),
            "Stock_ERP": st.column_config.NumberColumn("Stock ERP", format="%d env"),
            "Envases_Armados": st.column_config.NumberColumn(
                "📦 Env. Armados", min_value=0, step=1, format="%d"
            ),
            "Granel_g": st.column_config.NumberColumn(
                "⚖️ Granel (g)", min_value=0, step=50, format="%d g"
            ),
            "Origen": "Origen",
        },
        key=f"niv_conteo_editor_{niv_ver}",
    )

    faltantes_rows = []
    sobrantes_rows = []
    sum_armados = 0
    sum_granel_g = 0
    sum_equiv = 0
    for rid_idx, r_ed in df_conteo_edit.iterrows():
        rid = str(rid_idx)
        meta = meta_por_id.get(rid)
        if meta is None:
            continue
        stock_erp = int(meta["Stock_ERP"])
        gram_g = int(meta["Gramaje_g"])
        gram_eff = gram_g if gram_g > 0 else 100
        env_arm = int(round(max(0.0, float(r_ed.get("Envases_Armados", stock_erp) or 0))))
        granel_g = int(round(max(0.0, float(r_ed.get("Granel_g", 0) or 0))))
        real_val = int(round(((env_arm * gram_eff) + granel_g) / gram_eff))
        sum_armados += env_arm
        sum_granel_g += granel_g
        sum_equiv += real_val
        dif = real_val - stock_erp
        if dif < 0:
            faltantes_rows.append({
                "Id_Receta": rid,
                "Familia": meta["Familia"],
                "Producto": meta["Producto"],
                "Stock_ERP": stock_erp,
                "Envases_Armados": env_arm,
                "Granel_g": granel_g,
                "Conteo_Real": real_val,
                "Faltan": -dif,
                "Regalo_Degust": 0,
                "Descarte_Merma": 0,
                "Precio_Unit": float(meta["Precio_Venta"]),
            })
        elif dif > 0:
            sobrantes_rows.append({
                "Id_Receta": rid,
                "Familia": meta["Familia"],
                "Codigo": meta["Codigo"],
                "Producto": meta["Producto"],
                "Gramaje_g": gram_g,
                "Costo_KG_Ref": float(meta["Costo_KG_Ref"]),
                "Stock_ERP": stock_erp,
                "Envases_Armados": env_arm,
                "Granel_g": granel_g,
                "Conteo_Real": real_val,
                "Sobrante": dif,
            })

    st.caption(
        f"Totales físicos cargados: **📦 {sum_armados:,d} env. armados** + **⚖️ {sum_granel_g:,d} g a granel** "
        f"= **🏷️ {sum_equiv:,d} envases equivalentes**."
    )

    if not faltantes_rows and not sobrantes_rows:
        st.success("✅ El Conteo Real (Envases + Granel) coincide exactamente con el Stock ERP actual (sin diferencias).")
        return

    # --- BLOQUE A: FALTANTES (VENTA FERIA / REGALO / DESCARTE) ---
    if faltantes_rows:
        st.markdown("#### Paso 2 — Clasificá los envases que salieron (Venta Feria, Regalo o Descarte)")
        st.caption(
            "Todo envase que falta va por defecto a **Venta Feria**. Si alguno fue **Regalo / Degustación** o "
            "**Descarte / Rotura**, anotalo en su columna y el resto queda automáticamente como Venta Feria."
        )
        p1, p2, p3 = st.columns([2, 1.5, 1.2])
        cliente_feria = p1.text_input("🎪 Feria / Cliente / Motivo", value="Feria / Venta Directa", key="niv_cliente")
        pago_feria = p2.selectbox(
            "💳 Forma de Pago (Venta Feria)",
            ["Efectivo", "MercadoPago / QR", "Transferencia", "Débito / Crédito"],
            key="niv_pago",
        )
        fecha_niv = p3.date_input("📅 Fecha del cierre", value=datetime.now().date(), key="niv_fecha")

        df_falt_base = pd.DataFrame(faltantes_rows)
        meta_falt = {str(r["Id_Receta"]): r for _, r in df_falt_base.iterrows()}
        df_falt_view = df_falt_base.set_index("Id_Receta")[
            ["Familia", "Producto", "Stock_ERP", "Envases_Armados", "Granel_g", "Conteo_Real", "Faltan", "Regalo_Degust", "Descarte_Merma", "Precio_Unit"]
        ]
        df_falt_edit = st.data_editor(
            df_falt_view,
            use_container_width=True,
            disabled=["Familia", "Producto", "Stock_ERP", "Envases_Armados", "Granel_g", "Conteo_Real", "Faltan"],
            column_config={
                "Familia": "Familia",
                "Producto": "Producto",
                "Stock_ERP": st.column_config.NumberColumn("ERP", format="%d"),
                "Envases_Armados": st.column_config.NumberColumn("Armados", format="%d"),
                "Granel_g": st.column_config.NumberColumn("Granel (g)", format="%d g"),
                "Conteo_Real": st.column_config.NumberColumn("Total Real", format="%d"),
                "Faltan": st.column_config.NumberColumn("Faltan", format="%d"),
                "Regalo_Degust": st.column_config.NumberColumn("🎁 Regalo", min_value=0, step=1, format="%d"),
                "Descarte_Merma": st.column_config.NumberColumn("🗑️ Descarte", min_value=0, step=1, format="%d"),
                "Precio_Unit": st.column_config.NumberColumn("Precio Venta ($)", min_value=0.0, step=100.0, format="$ %.0f"),
            },
            key=f"niv_falt_editor_{niv_ver}",
        )

        errores_asig = []
        preview_items = []
        tot_vta_env, tot_vta_monto, tot_reg_env, tot_mer_env, tot_costo_mer = 0, 0.0, 0, 0, 0.0
        for rid_idx, r_f in df_falt_edit.iterrows():
            rid = str(rid_idx)
            meta = meta_por_id[rid]
            faltan = int(meta_falt[rid]["Faltan"])
            reg = max(0, int(round(float(r_f.get("Regalo_Degust", 0) or 0))))
            mer = max(0, int(round(float(r_f.get("Descarte_Merma", 0) or 0))))
            p_unit = max(0.0, float(r_f.get("Precio_Unit", meta["Precio_Venta"]) or 0.0))

            if reg + mer > faltan:
                errores_asig.append(
                    f"**{meta['Producto']}**: Regalos ({reg}) + Descartes ({mer}) suman {reg + mer}, pero solo faltan {faltan} envases."
                )
                continue

            vta = faltan - reg - mer
            gram_g = float(meta["Gramaje_g"]) if float(meta["Gramaje_g"]) > 0 else 100.0
            costo_env = (gram_g / 1000.0) * float(meta["Costo_KG_Ref"])
            tot_vta_env += vta
            tot_vta_monto += vta * p_unit
            tot_reg_env += reg
            tot_mer_env += mer
            tot_costo_mer += (reg + mer) * costo_env
            preview_items.append({
                "Id_Receta": rid,
                "Producto": meta["Producto"],
                "Gramaje_g": gram_g,
                "Venta_Feria": vta,
                "Precio_Unit": p_unit,
                "Subtotal_Feria": round(vta * p_unit, 2),
                "Regalo_Degust": reg,
                "Descarte_Merma": mer,
                "Nuevo_Stock_ERP": int(meta_falt[rid]["Conteo_Real"]),
            })

        for err_msg in errores_asig:
            st.error(err_msg)

        if not errores_asig and preview_items:
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("🛒 Venta Feria", f"{tot_vta_env} env", delta=f"$ {tot_vta_monto:,.0f}")
            m2.metric("🎁 Regalos / Degust.", f"{tot_reg_env} env")
            m3.metric("🗑️ Descartes / Mermas", f"{tot_mer_env} env")
            m4.metric("📉 Costo Regalos/Mermas", f"$ {tot_costo_mer:,.0f}")

            with st.expander("👁️ Ver resumen exacto antes de guardar", expanded=False):
                st.dataframe(
                    pd.DataFrame(preview_items)[
                        ["Producto", "Venta_Feria", "Precio_Unit", "Subtotal_Feria", "Regalo_Degust", "Descarte_Merma", "Nuevo_Stock_ERP"]
                    ],
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "Venta_Feria": st.column_config.NumberColumn("🛒 Venta Feria", format="%d env"),
                        "Precio_Unit": st.column_config.NumberColumn("Precio Unit.", format="$ %.0f"),
                        "Subtotal_Feria": st.column_config.NumberColumn("Subtotal $", format="$ %,.0f"),
                        "Regalo_Degust": st.column_config.NumberColumn("🎁 Regalo", format="%d"),
                        "Descarte_Merma": st.column_config.NumberColumn("🗑️ Descarte", format="%d"),
                        "Nuevo_Stock_ERP": st.column_config.NumberColumn("Nuevo Stock", format="%d env"),
                    },
                )

            if st.button("✅ Nivelar Stock y Registrar Ventas / Movimientos", type="primary", use_container_width=True, key="btn_confirmar_nivelacion"):
                with st.spinner("Sincronizando con RojoMalbec DB y descontando lotes por FIFO..."):
                    df_lp_f = load_data("lotes_produccion")
                    df_v_f = load_data("ventas")
                    df_r_f = load_data("recetas")
                    df_lotes_disp = calcular_lotes_terminados_disponibles(df_lp_f, df_v_f, df_r_f, incluir_archivados=False)

                    ts_rem = datetime.now().strftime("%y%m%d-%H%M")
                    fecha_v_str = f"{fecha_niv.strftime('%Y-%m-%d')} {datetime.now().strftime('%H:%M:%S')}"
                    cli_feria_txt = cliente_feria.strip() or "Feria / Venta Directa"
                    rem_feria = f"FER-{ts_rem}"
                    rem_regalo = f"REG-{ts_rem}"
                    rem_merma = f"MER-{ts_rem}"

                    filas_nuevas = []
                    for it in preview_items:
                        if it["Venta_Feria"] > 0:
                            filas_nuevas.extend(descontar_ventas_fifo_lotes(
                                nombre_producto=it["Producto"],
                                id_receta=it["Id_Receta"],
                                cantidad_envases=it["Venta_Feria"],
                                df_lotes_disp=df_lotes_disp,
                                df_r=df_r_f,
                                precio_unit_cliente=it["Precio_Unit"],
                                cliente=cli_feria_txt,
                                forma_pago=pago_feria,
                                vendedor="Feria",
                                remito_id=rem_feria,
                                fecha_venta=fecha_v_str,
                                gramaje_fallback=it["Gramaje_g"],
                            ))
                        if it["Regalo_Degust"] > 0:
                            filas_nuevas.extend(descontar_ventas_fifo_lotes(
                                nombre_producto=it["Producto"],
                                id_receta=it["Id_Receta"],
                                cantidad_envases=it["Regalo_Degust"],
                                df_lotes_disp=df_lotes_disp,
                                df_r=df_r_f,
                                precio_unit_cliente=0.0,
                                cliente="Regalo / Degustación",
                                forma_pago="Sin Cargo",
                                vendedor="Ajuste Stock (Regalo)",
                                remito_id=rem_regalo,
                                fecha_venta=fecha_v_str,
                                precio_base_rm_unit=0.0,
                                gramaje_fallback=it["Gramaje_g"],
                            ))
                        if it["Descarte_Merma"] > 0:
                            filas_nuevas.extend(descontar_ventas_fifo_lotes(
                                nombre_producto=it["Producto"],
                                id_receta=it["Id_Receta"],
                                cantidad_envases=it["Descarte_Merma"],
                                df_lotes_disp=df_lotes_disp,
                                df_r=df_r_f,
                                precio_unit_cliente=0.0,
                                cliente="Descarte / Merma",
                                forma_pago="Merma",
                                vendedor="Ajuste Stock (Descarte)",
                                remito_id=rem_merma,
                                fecha_venta=fecha_v_str,
                                precio_base_rm_unit=0.0,
                                gramaje_fallback=it["Gramaje_g"],
                            ))

                    if filas_nuevas:
                        append_data("ventas", pd.DataFrame(filas_nuevas))
                        st.session_state["ctrl_conteos_csv"] = {}
                        st.session_state["ctrl_csv_cleared"] = st.session_state.get("ctrl_csv_sig")
                        st.session_state["ctrl_niv_ver"] = st.session_state.get("ctrl_niv_ver", 0) + 1
                        rems = sorted({f["Remito_ID"] for f in filas_nuevas})
                        st.success(f"✅ Stock nivelado con éxito. Movimientos guardados ({', '.join(rems)}).")
                        st.rerun()

    # --- BLOQUE B: SOBRANTES (CONTEO REAL > STOCK ERP) ---
    if sobrantes_rows:
        st.divider()
        st.markdown("#### 📦 Sobrantes Detectados (Conteo Real mayor que ERP)")
        st.caption("Estos productos tienen más envases en el estante que los cargados en la ERP. Creá un lote de ajuste positivo para sumarlos al stock.")
        df_sobr = pd.DataFrame(sobrantes_rows)
        st.dataframe(
            df_sobr[["Familia", "Codigo", "Producto", "Stock_ERP", "Conteo_Real", "Sobrante"]],
            use_container_width=True,
            hide_index=True,
            column_config={
                "Stock_ERP": st.column_config.NumberColumn("Stock ERP", format="%d env"),
                "Conteo_Real": st.column_config.NumberColumn("Conteo Real", format="%d env"),
                "Sobrante": st.column_config.NumberColumn("➕ Sobran", format="+%d env"),
            },
        )
        if st.button("➕ Crear Lotes de Ajuste Positivo", key="btn_ajuste_sobrantes", use_container_width=True):
            with st.spinner("Cargando lotes de ajuste en RojoMalbec DB..."):
                _ = load_data("lotes_produccion")
                nuevos_lotes = construir_filas_lotes_ajuste(df_sobr)
                if nuevos_lotes:
                    append_data("lotes_produccion", pd.DataFrame(nuevos_lotes))
                    st.session_state["ctrl_conteos_csv"] = {}
                    st.session_state["ctrl_csv_cleared"] = st.session_state.get("ctrl_csv_sig")
                    st.session_state["ctrl_niv_ver"] = st.session_state.get("ctrl_niv_ver", 0) + 1
                    st.success(f"✅ Se crearon {len(nuevos_lotes)} lotes de ajuste positivo en Inventario.")
                    st.rerun()

def render_inventario_tab():
    st.subheader("📦 Inventario de Productos Terminados")
    
    df_lp = get_df("lotes_produccion")
    df_v = get_df("ventas")
    df_r = get_df("recetas")
    
    # Asegurar que las columnas de envases existan (para lotes antiguos)
    if not df_lp.empty:
        if "Cantidad_Envases" not in df_lp.columns:
            df_lp["Cantidad_Envases"] = 0.0
        if "Gramaje_Por_Envase" not in df_lp.columns:
            df_lp["Gramaje_Por_Envase"] = 0.0
        df_lp["Cantidad_Envases"] = pd.to_numeric(df_lp["Cantidad_Envases"], errors='coerce').fillna(0)
        df_lp["Gramaje_Por_Envase"] = pd.to_numeric(df_lp["Gramaje_Por_Envase"], errors='coerce').fillna(0)
    
    tab_visual, tab_resumen, tab_detalle, tab_trazabilidad, tab_editar = st.tabs([
        "📱 Control Visual (Celular)",
        "📊 Resumen por Producto", 
        "📋 Detalle por Lote", 
        "🔍 Trazabilidad ANMAT",
        "✏️ Completar Lotes Antiguos"
    ])

    # =============================================
    # TAB 0: CONTROL VISUAL Y PLANILLA PARA CELULAR
    # =============================================
    with tab_visual:
        st.markdown("### 📱 Planilla de Control Visual y Conteo en Estante")
        st.caption("Descargá la planilla en tu celular para recorrer los estantes y anotar la cantidad envasada real de cada producto.")

        df_ctrl = construir_tabla_control_stock(df_r, df_lp, df_v)
        if df_ctrl.empty:
            st.info("No hay productos activos en Recetas para controlar.")
        else:
            fecha_hoy = datetime.now().strftime("%d/%m/%Y %H:%M")
            fecha_slug = datetime.now().strftime("%Y%m%d")

            c1, c2, c3, c4 = st.columns(4)
            n_tot = len(df_ctrl)
            n_ok = int((df_ctrl["Stock_ERP_Envases"] >= 10).sum())
            n_bajo = int(((df_ctrl["Stock_ERP_Envases"] > 0) & (df_ctrl["Stock_ERP_Envases"] < 10)).sum())
            n_cero = int((df_ctrl["Stock_ERP_Envases"] <= 0).sum())
            c1.metric("🏷️ Productos Activos", n_tot)
            c2.metric("🟢 Stock OK (≥10)", n_ok)
            c3.metric("🟡 Stock Bajo (1-9)", n_bajo)
            c4.metric("🔴 Sin Stock (0)", n_cero)

            # Botones de descarga móvil / Excel / PDF
            st.markdown("#### ⬇️ Descargar Planilla para el Celular o Depósito")
            dl1, dl2, dl3 = st.columns(3)

            html_bytes = generar_html_celular_control_stock(df_ctrl, fecha_hoy)
            dl1.download_button(
                label="📱 App Celular Táctil (.html)",
                data=html_bytes,
                file_name=f"Control_Stock_Celular_RojoMalbec_{fecha_slug}.html",
                mime="text/html",
                type="primary",
                use_container_width=True,
                help="Abrila en Chrome/Safari del celular sin internet: botones +/- gigantes, guarda sola y envía el conteo por WhatsApp."
            )

            xlsx_bytes = generar_excel_control_stock(df_ctrl, fecha_hoy)
            if xlsx_bytes:
                dl2.download_button(
                    label="📊 Planilla Excel (.xlsx)",
                    data=xlsx_bytes,
                    file_name=f"Control_Stock_Visual_RojoMalbec_{fecha_slug}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    use_container_width=True,
                    help="Ideal para abrir en Excel o Google Sheets del celular con columna amarilla editable y diferencia automática."
                )

            pdf_bytes = generar_pdf_control_stock(df_ctrl, fecha_hoy)
            if pdf_bytes:
                dl3.download_button(
                    label="📄 Hoja A4 Imprimir (.pdf)",
                    data=pdf_bytes,
                    file_name=f"Control_Stock_Imprimir_RojoMalbec_{fecha_slug}.pdf",
                    mime="application/pdf",
                    use_container_width=True,
                    help="Planilla A4 ordenada por familia con recuadros grandes para anotar a mano."
                )

            st.divider()

            with st.expander("📋 Ver listado solo-lectura de Stock ERP y Semáforo", expanded=False):
                # Filtros visuales en pantalla
                fc1, fc2, fc3 = st.columns([2, 1.4, 1.4])
                busqueda = fc1.text_input("🔍 Buscar producto o código", "", key="ctrl_visual_q")
                fam_sel = fc2.selectbox(
                    "Familia",
                    ["🏠 Todas", "🧂 Sales", "🌿 Blends", "🌶️ Pimientas", "🍵 Tés"],
                    key="ctrl_visual_fam",
                )
                est_sel = fc3.selectbox(
                    "Estado Stock ERP",
                    ["Todos", "🔴 Sin Stock", "🟡 Bajo (<10)", "🟢 OK"],
                    key="ctrl_visual_est",
                )

                df_ver = df_ctrl.copy()
                if busqueda.strip():
                    q_low = busqueda.strip().lower()
                    df_ver = df_ver[
                        df_ver["Producto"].str.lower().str.contains(q_low, na=False)
                        | df_ver["Codigo"].str.lower().str.contains(q_low, na=False)
                    ]
                if fam_sel != "🏠 Todas":
                    df_ver = df_ver[df_ver["Familia"] == fam_sel]
                if est_sel != "Todos":
                    df_ver = df_ver[df_ver["Estado"] == est_sel]

                cols_vista = ["Familia", "Codigo", "Producto", "Gramaje_g", "Stock_ERP_Envases", "Estado", "Lotes_ERP"]
                st.dataframe(
                    df_ver[cols_vista],
                    use_container_width=True,
                    hide_index=True,
                    height=420,
                    column_config={
                        "Familia": "Familia",
                        "Codigo": "Código",
                        "Producto": "Producto",
                        "Gramaje_g": st.column_config.NumberColumn("Envase (g)", format="%d g"),
                        "Stock_ERP_Envases": st.column_config.NumberColumn("Stock ERP (Env.)", format="%d env"),
                        "Estado": "Semáforo",
                        "Lotes_ERP": "Lotes Activos",
                    },
                )

            st.divider()
            _render_nivelacion_stock(df_ctrl, df_r)

    if df_lp.empty:
        with tab_resumen:
            st.info("No hay lotes de producción registrados. Vaya a Producción para cargar un lote.")
        return
    
    # =============================================
    # TAB 1: RESUMEN POR PRODUCTO
    # =============================================
    with tab_resumen:
        st.markdown("### Stock Disponible por Producto")
        
        df_disp_res = calcular_lotes_terminados_disponibles(df_lp, df_v, df_r, incluir_archivados=True)
        if not df_disp_res.empty:
            df_disp_res["Valor_Lote"] = df_disp_res["KG_Disponibles"] * df_disp_res["Costo_Unitario_KG"]
            resumen = df_disp_res.groupby("Producto").agg({
                "Envases_Disponibles": "sum",
                "KG_Disponibles": "sum",
                "Valor_Lote": "sum",
                "Gramaje_Por_Envase": "first"
            }).reset_index()
        else:
            resumen = pd.DataFrame(columns=["Producto", "Envases_Disponibles", "KG_Disponibles", "Valor_Lote", "Gramaje_Por_Envase"])
        
        resumen = resumen.rename(columns={"KG_Disponibles": "Stock_KG", "Valor_Lote": "Valor_Stock"})
        
        # Mostrar métricas principales
        col1, col2, col3, col4 = st.columns(4)
        total_envases = resumen["Envases_Disponibles"].sum()
        total_kg = resumen["Stock_KG"].sum()
        total_valor = resumen["Valor_Stock"].sum()
        productos_con_stock = len(resumen[resumen["Envases_Disponibles"] > 0])
        
        col1.metric("📦 Total Envases Disponibles", f"{total_envases:,.0f}")
        col2.metric("⚖️ Total Stock (KG)", f"{total_kg:,.2f} kg")
        col3.metric("💰 Valor Total Stock", f"$ {total_valor:,.2f}")
        col4.metric("🏷️ Productos con Stock", f"{productos_con_stock}")
        
        st.markdown("---")
        
        # Tabla resumen
        st.dataframe(
            resumen[["Producto", "Envases_Disponibles", "Stock_KG", "Valor_Stock"]].style.format({
                "Envases_Disponibles": "{:.0f} env",
                "Stock_KG": "{:.2f} kg",
                "Valor_Stock": "$ {:,.2f}"
            }),
            use_container_width=True,
            column_config={
                "Producto": "Producto",
                "Envases_Disponibles": st.column_config.NumberColumn("Envases en Stock"),
                "Stock_KG": st.column_config.NumberColumn("Kilos en Stock"),
                "Valor_Stock": st.column_config.NumberColumn("Valuación (Costo)")
            }
        )
        
        # Alertas de stock bajo
        st.markdown("### ⚠️ Alertas de Stock")
        sin_stock = resumen[resumen["Envases_Disponibles"] <= 0]
        if not sin_stock.empty:
            st.error(f"**{len(sin_stock)} producto(s) sin stock:** {', '.join(sin_stock['Producto'].tolist())}")
        else:
            st.success("✅ Todos los productos tienen stock disponible")
    
    # =============================================
    # TAB 2: DETALLE POR LOTE
    # =============================================
    with tab_detalle:
        st.markdown("### Detalle de Lotes de Producción")
        
        # Filtro por producto
        productos = ["Todos"] + sorted(df_lp["Producto"].unique().tolist())
        producto_sel = st.selectbox("Filtrar por Producto", productos)
        
        df_mostrar = df_lp.copy()
        if producto_sel != "Todos":
            df_mostrar = df_mostrar[df_mostrar["Producto"] == producto_sel]
        
        # Ordenar por fecha más reciente
        df_mostrar = df_mostrar.sort_values("Fecha_Produccion", ascending=False)
        
        st.dataframe(
            df_mostrar[["Lote_Produccion", "Producto", "Fecha_Produccion", "Cantidad_Envases", 
                        "Gramaje_Por_Envase", "Kilos_Producidos", "Costo_Unitario_KG"]].style.format({
                "Cantidad_Envases": "{:.0f}",
                "Gramaje_Por_Envase": "{:.0f} g",
                "Kilos_Producidos": "{:.3f} kg",
                "Costo_Unitario_KG": "$ {:.4f}"
            }),
            use_container_width=True,
            column_config={
                "Lote_Produccion": "Código Lote",
                "Producto": "Producto",
                "Fecha_Produccion": "Fecha Producción",
                "Cantidad_Envases": st.column_config.NumberColumn("Envases", help="Cantidad de envases producidos"),
                "Gramaje_Por_Envase": st.column_config.NumberColumn("Gramaje", help="Gramos por envase"),
                "Kilos_Producidos": st.column_config.NumberColumn("Kilos", help="Kilos totales producidos"),
                "Costo_Unitario_KG": st.column_config.NumberColumn("Costo/KG", help="Costo por kilo")
            }
        )
        
        # --- EXPORTACIÓN DE ETIQUETAS PNG ---
        st.markdown("---")
        st.subheader("🖨️ Generar Etiqueta de Lote (PNG)")
        st.caption("Seleccioná un lote de la tabla para descargar su etiqueta en formato imagen.")
        
        if not df_mostrar.empty:
            lotes_list = df_mostrar["Lote_Produccion"].unique()
            lote_seleccionado = st.selectbox("Lote a Imprimir:", lotes_list)
            
            if lote_seleccionado:
                lote_data = df_mostrar[df_mostrar["Lote_Produccion"] == lote_seleccionado].iloc[0]
                fecha_elab_str = str(lote_data.get("Fecha_Produccion", ""))[:10]
                
                try:
                    fecha_obj = pd.to_datetime(fecha_elab_str)
                    mes_elab = f"{fecha_obj.month:02d}/{fecha_obj.year}"
                    mes_vto = f"{fecha_obj.month:02d}/{fecha_obj.year + 1}"
                except:
                    mes_elab = "S/D"
                    mes_vto = "S/D"
                
                from modules.etiquetas_png import generar_etiqueta_lote_png
                png_data = generar_etiqueta_lote_png("RNE: 04006325 - RNPA E/T.", lote_seleccionado, mes_elab, mes_vto)
                
                if png_data:
                    st.download_button(
                        label="🖼️ Descargar Etiqueta (PNG)",
                        data=png_data,
                        file_name=f"Etiqueta_{lote_seleccionado}.png",
                        mime="image/png",
                        type="primary"
                    )

        # --- EXPORTACIÓN PARA INKJET ---
        st.markdown("---")
        st.subheader("📥 Exportar Lista para Impresora Inkjet (ASJet)")
        st.caption("Genera un CSV con Lote (incluye RNE/RNPA), Elaboración y Vencimiento (12 meses).")
        
        from modules.data_manager import prepare_inkjet_export
        # Usamos los datos filtrados (df_mostrar) para generar el texto
        txt_content = prepare_inkjet_export(df_mostrar)
        
        if txt_content:
            st.download_button(
                label="⬇️ Descargar TXT para ASJet",
                data=txt_content,
                file_name=f"lotes_asjet_{pd.Timestamp.now().strftime('%Y%m%d')}.txt",
                mime="text/plain",
                help="Copiá este archivo .txt al pendrive para la impresora Asjet."
            )
            
            with st.expander("Ver vista previa del texto"):
                st.code(txt_content)
    
    # =============================================
    # TAB 3: TRAZABILIDAD ANMAT
    # =============================================
    with tab_trazabilidad:
        st.markdown("### 🔍 Trazabilidad ANMAT - Lotes de Ingredientes por Producción")
        st.info("Seleccione un lote de producción para ver qué lotes de ingredientes se usaron.")
        
        df_traz = get_df("lotes_produccion_det")
        
        if df_traz.empty:
            st.warning("⚠️ No hay datos de trazabilidad registrados. Los lotes producidos a partir de ahora incluirán esta información.")
        else:
            # Selector de lote
            lotes_con_traz = df_traz["Lote_Produccion"].unique().tolist()
            lote_sel_traz = st.selectbox("Seleccionar Lote de Producción", sorted(lotes_con_traz, reverse=True))
            
            if lote_sel_traz:
                # Mostrar info del lote
                lote_info = df_lp[df_lp["Lote_Produccion"] == lote_sel_traz]
                if not lote_info.empty:
                    info = lote_info.iloc[0]
                    col_a, col_b, col_c = st.columns(3)
                    col_a.metric("Producto", info["Producto"])
                    col_b.metric("Kilos Producidos", f"{info['Kilos_Producidos']:.3f} kg")
                    col_c.metric("Fecha", str(info["Fecha_Produccion"])[:10])
                
                st.markdown("---")
                st.markdown("#### Ingredientes Usados y sus Lotes de Origen:")
                
                # Mostrar detalle de trazabilidad
                df_detalle = df_traz[df_traz["Lote_Produccion"] == lote_sel_traz].copy()
                
                st.dataframe(
                    df_detalle[["Ingrediente", "Cantidad_Usada", "Unidad_Base", "Lote_Proveedor", "Fecha_Vencimiento"]],
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "Ingrediente": "Ingrediente",
                        "Cantidad_Usada": st.column_config.NumberColumn("Cantidad", format="%.3f"),
                        "Unidad_Base": "Unidad",
                        "Lote_Proveedor": "Lote Proveedor",
                        "Fecha_Vencimiento": "Vencimiento"
                    }
                )
                
                # Resumen para imprimir
                with st.expander("📄 Ver en formato para imprimir"):
                    st.markdown(f"### Trazabilidad Lote: {lote_sel_traz}")
                    if not lote_info.empty:
                        st.markdown(f"**Producto:** {info['Producto']}  \n**Fecha:** {info['Fecha_Produccion']}  \n**Cantidad:** {info['Kilos_Producidos']:.3f} kg")
                    st.markdown("---")
                    st.markdown("**Ingredientes utilizados:**")
                    for _, row in df_detalle.iterrows():
                        venc = row['Fecha_Vencimiento'] if row['Fecha_Vencimiento'] else 'N/A'
                        st.markdown(f"- {row['Ingrediente']}: {row['Cantidad_Usada']:.3f} {row['Unidad_Base']} → Lote: **{row['Lote_Proveedor']}** (Venc: {venc})")
    
    # =============================================
    # TAB 4: COMPLETAR LOTES ANTIGUOS
    # =============================================
    with tab_editar:
        st.markdown("### ✏️ Corregir Información de Lotes")
        st.info("Use esta sección para ajustar datos de lotes mal registrados o completar información faltante.")
        
        lote_sel = st.selectbox("Seleccionar Lote a Corregir", df_lp["Lote_Produccion"].tolist())
        
        if lote_sel:
            lote_match = df_lp[df_lp["Lote_Produccion"] == lote_sel]
            if lote_match.empty:
                st.warning("No se encontró información del lote seleccionado.")
                return
            lote_info = lote_match.iloc[0]
            
            # Formulario de corrección manual
            with st.form("form_corregir_lote"):
                st.markdown(f"**Lote:** {lote_sel} | **Producto:** {lote_info['Producto']}")
                
                col1, col2 = st.columns(2)
                # Si el usuario cambia los kilos, recalculamos el total para que sea transparente
                n_kilos = col1.number_input("Kilos Producidos Reales", value=float(lote_info['Kilos_Producidos']), format="%.3f")
                n_costo_kg = col2.number_input("Costo Unitario Real ($/KG)", value=float(lote_info['Costo_Unitario_KG']), format="%.2f")
                
                col3, col4 = st.columns(2)
                n_envases = col3.number_input("Cantidad de Envases", value=int(lote_info['Cantidad_Envases']), step=1)
                n_gramaje = col4.number_input("Gramaje por Envase (g)", value=float(lote_info['Gramaje_Por_Envase']), step=1.0)
                
                submitted = st.form_submit_button("💾 ACTUALIZAR DATOS DEL LOTE", type="primary")
                
                if submitted:
                    df_lp_current = get_df("lotes_produccion")
                    idx = df_lp_current[df_lp_current["Lote_Produccion"] == lote_sel].index[0]
                    
                    df_lp_current.at[idx, "Kilos_Producidos"] = n_kilos
                    df_lp_current.at[idx, "Costo_Unitario_KG"] = n_costo_kg
                    df_lp_current.at[idx, "Costo_Total_MateriaPrima"] = n_kilos * n_costo_kg
                    df_lp_current.at[idx, "Cantidad_Envases"] = n_envases
                    df_lp_current.at[idx, "Gramaje_Por_Envase"] = n_gramaje
                    
                    save_data("lotes_produccion", df_lp_current)
                    st.success(f"✅ Lote {lote_sel} actualizado: {n_kilos}kg a ${n_costo_kg}/kg.")
                    st.rerun()

            st.divider()
            
            # Herramienta de Recálculo Automático
            st.markdown("#### 🔄 Herramienta de Recálculo Teórico")
            st.markdown("Si el lote se registró con un costo erróneo (ej. $3/kg), use este botón para calcular lo que **debería** costar según los precios actuales de los ingredientes.")
            
            if st.button("Calcular Costo Teórico según Receta"):
                from modules.conversions import convertir_a_base
                # 1. Obtener datos necesarios
                rid = lote_info['Id_Receta']
                df_rd = get_df("recetas_det")
                df_r = get_df("recetas")
                df_i = get_df("ingredientes")
                
                r_match = df_r[df_r["Id"] == rid]
                if r_match.empty:
                    st.error("No se encontró la receta base.")
                    return
                r_data = r_match.iloc[0]
                base_g = r_data["Base_g"]
                # Usamos los kilos actuales del lote para el factor
                kilos_lote = float(lote_info['Kilos_Producidos'])
                if kilos_lote == 0: kilos_lote = 1.0 # Evitar división por cero
                
                factor = (kilos_lote * 1000) / base_g if base_g > 0 else 1
                detalles = df_rd[df_rd["Id_Receta"] == rid]
                cpp_map = df_i.set_index("Nombre")["Costo"].to_dict()
                
                nuevo_costo_total = 0
                for _, req in detalles.iterrows():
                    ing = req["Ingrediente"]
                    cant_base = convertir_a_base(req["Cantidad"] * factor, str(req["Unidad_Consumo"]).lower())
                    precio_ing = cpp_map.get(ing, 0.0)
                    nuevo_costo_total += cant_base * precio_ing
                
                nuevo_costo_unit = nuevo_costo_total / kilos_lote
                
                st.session_state['nuevo_costo_calc'] = {
                    'lote': lote_sel,
                    'unit': nuevo_costo_unit,
                    'total': nuevo_costo_total
                }

            if 'nuevo_costo_calc' in st.session_state and st.session_state['nuevo_costo_calc']['lote'] == lote_sel:
                calc = st.session_state['nuevo_costo_calc']
                st.warning(f"Costo Teórico Calculado: **${calc['unit']:,.2f} / KG** (Total: ${calc['total']:,.2f})")
                
                if st.button("CONFIRMAR Y APLICAR ESTE COSTO AL LOTE"):
                    df_lp_current = get_df("lotes_produccion")
                    idx = df_lp_current[df_lp_current["Lote_Produccion"] == lote_sel].index[0]
                    df_lp_current.at[idx, "Costo_Unitario_KG"] = calc['unit']
                    df_lp_current.at[idx, "Costo_Total_MateriaPrima"] = calc['total']
                    save_data("lotes_produccion", df_lp_current)
                    
                    del st.session_state['nuevo_costo_calc']
                    st.success("✅ Costo actualizado con éxito.")
                    st.rerun()
                
                if st.button("Cancelar Recálculo"):
                    del st.session_state['nuevo_costo_calc']
                    st.rerun()

            st.divider()
            
            # ZONA DE PELIGRO: Eliminar Lote
            st.markdown("#### ⚠️ Zona de Peligro: Eliminar Lote")
            st.error("¡Atención! Eliminar un lote es una acción irreversible.")
            
            # Verificar si tiene ventas
            df_v = get_df("ventas")
            ventas_lote = df_v[df_v["Lote_Produccion"] == lote_sel]
            
            if not ventas_lote.empty:
                st.warning(f"No se puede eliminar el lote **{lote_sel}** porque ya tiene {len(ventas_lote)} ventas registradas. Debe anular las ventas primero.")
            else:
                col_del1, col_del2 = st.columns(2)
                
                if col_del1.button("🔥 ELIMINAR LOTE (SIN REVERTIR STOCK)", help="Solo borra el lote del inventario, los ingredientes consumidos NO vuelven al stock."):
                    df_lp_current = get_df("lotes_produccion")
                    df_lp_current = df_lp_current[df_lp_current["Lote_Produccion"] != lote_sel]
                    save_data("lotes_produccion", df_lp_current)
                    st.success(f"Lote {lote_sel} eliminado.")
                    st.rerun()
                
                if col_del2.button("⏪ ELIMINAR Y REVERTIR CONSUMO STOCK", type="primary", help="Borra el lote y DEVUELVE los ingredientes al stock (borrando los consumos asociados)."):
                    # 1. Borrar Stock Log (Salidas asociadas a este lote)
                    df_sl_current = get_df("stock_log")
                    df_sl_current = df_sl_current[~((df_sl_current["Lote_Proveedor"] == lote_sel) & (df_sl_current["Tipo_Movimiento"] == "SALIDA"))]
                    save_data("stock_log", df_sl_current)
                    
                    # 2. Borrar Trazabilidad
                    df_traz_current = get_df("lotes_produccion_det")
                    df_traz_current = df_traz_current[df_traz_current["Lote_Produccion"] != lote_sel]
                    save_data("lotes_produccion_det", df_traz_current)
                    
                    # 3. Borrar Lote de Producción
                    df_lp_current = get_df("lotes_produccion")
                    df_lp_current = df_lp_current[df_lp_current["Lote_Produccion"] != lote_sel]
                    save_data("lotes_produccion", df_lp_current)
                    
                    st.success(f"✅ Lote {lote_sel} eliminado y stock de materiales restaurado.")
                    st.rerun()
