
import streamlit as st
import pandas as pd
import json
from datetime import datetime
from modules.data_manager import (
    get_df,
    load_data,
    save_data,
    append_data,
    normalizar_nombre_clave,
    construir_indice_recetas,
    calcular_lotes_terminados_disponibles,
    descontar_ventas_fifo_lotes,
)

def render_pedidos_b2b():
    st.subheader("📦 Pedidos Mayoristas Pendientes")
    st.info("Revisá los pedidos B2B sincronizados desde el POS. Confirmalos para descontar stock y generar la venta.")
    
    try:
        df_pedidos = get_df("Pedidos_B2B")
    except Exception:
        st.warning("No se encontró la base de datos de Pedidos_B2B.")
        return

    if df_pedidos.empty:
        st.success("No hay pedidos B2B pendientes.")
        return
        
    pendientes = df_pedidos[df_pedidos["Estado"].astype(str).str.strip() == "Pendiente"]
    
    if pendientes.empty:
        st.success("No hay pedidos B2B pendientes.")
        return
        
    for idx, row in pendientes.iterrows():
        with st.expander(f"Pedido: {row['Cliente']} - {row['Fecha']} - Total: ${row['Total']}"):
            st.write(f"**ID Pedido:** {row['Pedido_ID']}")
            try:
                items = json.loads(row["Items_JSON"])
                df_items = pd.DataFrame(items)
                cols_ver = [c for c in ["nombre", "cantidad", "precioFinal"] if c in df_items.columns]
                st.dataframe(df_items[cols_ver] if cols_ver else df_items, use_container_width=True)
            except Exception:
                st.write(row["Items_JSON"])
                
            col1, col2 = st.columns(2)
            with col1:
                if st.button("✅ Confirmar Venta y Descontar Stock", key=f"conf_{idx}"):
                    confirmar_pedido(idx, row)
                    st.rerun()
            with col2:
                if st.button("❌ Dar de Baja (Rechazar)", key=f"canc_{idx}"):
                    df_ped_fresh = load_data("Pedidos_B2B")
                    df_ped_fresh.loc[df_ped_fresh["Pedido_ID"] == row["Pedido_ID"], "Estado"] = "Cancelado"
                    save_data("Pedidos_B2B", df_ped_fresh)
                    st.rerun()


def confirmar_pedido(idx, row):
    """Confirma un pedido B2B/Preventa descontando FIFO sobre los lotes activos y registrando en ventas."""
    with st.spinner("Procesando pedido y descontando stock..."):
        try:
            items = json.loads(row["Items_JSON"])
        except Exception:
            st.error("Error leyendo items del pedido.")
            return

        df_ventas = load_data("ventas")
        df_lp = load_data("lotes_produccion")
        df_recetas = load_data("recetas")
        df_disp = calcular_lotes_terminados_disponibles(df_lp, df_ventas, df_recetas, incluir_archivados=True)
        _, por_nombre = construir_indice_recetas(df_recetas)

        nuevas_ventas = []
        fecha_vta = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        remito_id = str(row.get("Pedido_ID", "")).strip()
        cliente_nom = str(row.get("Cliente", "Mayorista B2B")).strip()

        for it in items:
            nom_it = str(it.get("nombre", "")).strip()
            cant = int(float(it.get("cantidad", 1) or 1))
            precio_final = float(it.get("precioFinal", it.get("precio", 0)) or 0)
            precio_base = float(it.get("precioBase", precio_final) or precio_final)
            canal = str(it.get("canal", "B2B")).strip()
            vend = str(it.get("vendedor", "B2B POS")).strip()

            rec_row = por_nombre.get(normalizar_nombre_clave(nom_it))
            rid_str = ""
            gram_rec = 100.0
            if rec_row is not None:
                rid_str = str(int(float(rec_row.get("Id", 0))))
                gram_rec = float(str(rec_row.get("Gramaje_Venta", 100) or 100).replace(",", "."))
                nom_it = str(rec_row.get("Nombre", nom_it))

            filas_it = descontar_ventas_fifo_lotes(
                nombre_producto=nom_it,
                id_receta=rid_str,
                cantidad_envases=cant,
                df_lotes_disp=df_disp,
                df_r=df_recetas,
                precio_unit_cliente=precio_final,
                cliente=cliente_nom,
                forma_pago=canal or "B2B",
                vendedor=vend or "B2B POS",
                remito_id=remito_id,
                fecha_venta=fecha_vta,
                precio_base_rm_unit=precio_base,
                estado_comision="Pagada" if vend in ("Rojo Malbec (Directo)", "B2B POS") else "Pendiente",
                allow_overdraw=True,
                gramaje_fallback=gram_rec,
            )
            nuevas_ventas.extend(filas_it)

        if nuevas_ventas:
            append_data("ventas", pd.DataFrame(nuevas_ventas))
            st.session_state["ventas"] = load_data("ventas")

        df_ped_fresh = load_data("Pedidos_B2B")
        df_ped_fresh.loc[df_ped_fresh["Pedido_ID"] == remito_id, "Estado"] = "Confirmado"
        save_data("Pedidos_B2B", df_ped_fresh)
        st.success("¡Pedido confirmado y stock descontado con éxito!")
