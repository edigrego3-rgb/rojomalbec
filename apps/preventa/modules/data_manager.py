import streamlit as st
import pandas as pd
import gspread

SHEET_NAME = "RojoMalbec DB"

def get_connection():
    if "gsheets_conn" not in st.session_state:
        try:
            creds_dict = {
                "type": st.secrets["gcp_service_account"]["type"],
                "project_id": st.secrets["gcp_service_account"]["project_id"],
                "private_key_id": st.secrets["gcp_service_account"]["private_key_id"],
                "private_key": st.secrets["gcp_service_account"]["private_key"],
                "client_email": st.secrets["gcp_service_account"]["client_email"],
                "client_id": st.secrets["gcp_service_account"]["client_id"],
                "auth_uri": st.secrets["gcp_service_account"]["auth_uri"],
                "token_uri": st.secrets["gcp_service_account"]["token_uri"],
                "auth_provider_x509_cert_url": st.secrets["gcp_service_account"]["auth_provider_x509_cert_url"],
                "client_x509_cert_url": st.secrets["gcp_service_account"]["client_x509_cert_url"],
            }
            gc = gspread.service_account_from_dict(creds_dict)
            st.session_state["gsheets_conn"] = gc
        except Exception as e:
            st.error(f"Error de conexión: {e}")
            return None
    return st.session_state["gsheets_conn"]

@st.cache_data(ttl=600) # Caché por 10 minutos para que sea rápido pero actualizado
def load_catalog_data():
    gc = get_connection()
    if not gc:
        return pd.DataFrame()
    
    try:
        sh = gc.open(SHEET_NAME)
        ws = sh.worksheet("recetas")
        raw_data = ws.get_all_values()
        
        if not raw_data:
            return pd.DataFrame()
            
        headers = [str(h).strip() for h in raw_data[0]]
        df = pd.DataFrame(raw_data[1:], columns=headers)
        
        # Filtrar solo columnas necesarias para el B2B
        cols_necesarias = ["Nombre", "Precio_Mayorista", "Precio_Venta", "PVP_Sugerido", "Markup_Revendedor", "Visible_B2B", "Archivada"]
        for col in cols_necesarias:
            if col not in df.columns:
                if col == "Visible_B2B":
                    df[col] = "1"  # Por defecto todos visibles
                elif col == "Archivada":
                    df[col] = "False"
                else:
                    df[col] = 0.0
                
        # Filtrar recetas archivadas
        df = df[df["Archivada"].astype(str).str.lower() != "true"]
                
        # Limpiar números
        for col in ["Precio_Mayorista", "Precio_Venta", "PVP_Sugerido", "Markup_Revendedor"]:
            df[col] = df[col].astype(str).str.replace(',', '.', regex=False).str.strip()
            df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0.0).astype(float)
        
        # Parsear visibilidad: "1", "TRUE", "SI", "SÍ" = visible; todo lo demás = oculto
        df["Visible_B2B"] = df["Visible_B2B"].astype(str).str.strip().str.upper()
        df["Visible_B2B"] = df["Visible_B2B"].apply(lambda x: x in ["1", "TRUE", "SI", "SÍ", "YES", ""])
            
        # Filtrar solo los que tienen precio mayorista > 0
        df = df[df["Precio_Mayorista"] > 0]
        
        return df.sort_values("Nombre")
    except Exception as e:
        st.error(f"Error descargando datos: {e}")
        return pd.DataFrame()


@st.cache_data(ttl=3600)
def get_vendedores():
    gc = get_connection()
    if not gc:
        return ["Vendedor Autorizado"]
    
    try:
        sh = gc.open(SHEET_NAME)
        ws = sh.worksheet("vendedores")
        raw_data = ws.col_values(1) # Asumimos que los nombres estan en la columna A
        vendedores = [v.strip() for v in raw_data if v.strip() and v.lower() not in ['nombre', 'vendedor', 'vendedores']]
        return vendedores if vendedores else ["Vendedor Autorizado"]
    except Exception as e:
        return ["Vendedor Autorizado"]


@st.cache_data(ttl=60) # Refresco rapido para que tome las claves al instante
def get_vendedores_auth():
    gc = get_connection()
    if not gc:
        return {"Vendedor Autorizado": "Rush2112"}
    try:
        sh = gc.open(SHEET_NAME)
        ws = sh.worksheet("vendedores")
        raw_data = ws.get_all_records(default_blank="")
        auth_dict = {}
        for row in raw_data:
            nombre = str(row.get("Nombre", "")).strip()
            clave = str(row.get("Clave", "")).strip()
            activo = str(row.get("Activo", "True")).strip().lower()
            if nombre and activo in ["true", "1", "sí", "si", "yes"]:
                auth_dict[nombre] = clave
        return auth_dict if auth_dict else {"Vendedor Autorizado": "Rush2112"}
    except Exception as e:
        return {"Vendedor Autorizado": "Rush2112"}

def guardar_visibilidad(nombres_visibles, todos_los_nombres):
    """
    Guarda en la hoja de Google Sheets qué productos son visibles en el B2B.
    nombres_visibles: lista de nombres que deben estar visibles
    todos_los_nombres: lista de TODOS los nombres de productos
    """
    gc = get_connection()
    if not gc:
        return False
    
    try:
        sh = gc.open(SHEET_NAME)
        ws = sh.worksheet("recetas")
        raw_data = ws.get_all_values()
        headers = [str(h).strip() for h in raw_data[0]]
        
        # Buscar o crear la columna Visible_B2B
        if "Visible_B2B" in headers:
            col_idx = headers.index("Visible_B2B") + 1  # gspread usa 1-indexed
        else:
            # Agregar la columna al final
            col_idx = len(headers) + 1
            ws.update_cell(1, col_idx, "Visible_B2B")
        
        # Buscar la columna Nombre
        nombre_col_idx = headers.index("Nombre")
        
        # Actualizar cada fila
        celdas_a_actualizar = []
        for row_idx, row in enumerate(raw_data[1:], start=2):  # start=2 porque fila 1 es header
            nombre_fila = str(row[nombre_col_idx]).strip()
            if nombre_fila in nombres_visibles:
                valor = "1"
            elif nombre_fila in todos_los_nombres:
                valor = "0"
            else:
                continue
            celdas_a_actualizar.append(gspread.Cell(row_idx, col_idx, valor))
        
        if celdas_a_actualizar:
            ws.update_cells(celdas_a_actualizar)
        
        # Limpiar caché para que se reflejen los cambios
        st.cache_data.clear()
        return True
        
    except Exception as e:
        st.error(f"Error guardando visibilidad: {e}")
        return False



@st.cache_data(ttl=300)
def get_estadisticas_vendedor(vendedor_nombre):
    stats = {
        'Comisiones': 0.0,
        'Total_Envases': 0,
        'Categorias': {
            'Sales': 0,
            'Blends': 0,
            'Tés': 0,
            'Pimientas': 0,
            'Otros': 0
        }
    }
    if not vendedor_nombre:
        return stats
        
    gc = get_connection()
    if not gc: return stats
    
    try:
        sh = gc.open(SHEET_NAME)
        # Bajar ventas
        ws_v = sh.worksheet("ventas")
        ventas = ws_v.get_all_records(default_blank="", value_render_option="UNFORMATTED_VALUE")
        
        # Filtrar ventas del vendedor
        ventas_vendedor = [v for v in ventas if str(v.get("Vendedor", "")).strip().lower() == vendedor_nombre.strip().lower()]
        if not ventas_vendedor:
            return stats
            
        # Bajar lotes para cruzar datos
        ws_l = sh.worksheet("lotes_produccion")
        lotes = ws_l.get_all_records(default_blank="", value_render_option="UNFORMATTED_VALUE")
        dict_lotes = {str(l.get("Lote_Produccion", "")).strip(): l for l in lotes}
        
        for v in ventas_vendedor:
            lote_id = str(v.get("Lote_Produccion", "")).strip()
            
            raw_kg = str(v.get("Cantidad_Vendida_KG", "0.0")).replace(',', '.')
            try:
                kg_vendidos = float(raw_kg)
            except:
                kg_vendidos = 0.0
                
            raw_comision = str(v.get("Comision_Vendedor", "0.0")).replace(',', '.')
            try:
                comision = float(raw_comision)
            except:
                comision = 0.0
                
            stats['Comisiones'] += comision
            
            lote_info = dict_lotes.get(lote_id, {})
            gramaje = float(lote_info.get("Gramaje_Por_Envase", 1000.0) or 1000.0)
            if gramaje <= 0: gramaje = 1000.0
            
            envases = int(round((kg_vendidos * 1000) / gramaje))
            if envases <= 0 and kg_vendidos > 0: envases = 1
            
            stats['Total_Envases'] += envases
            
            prod = str(lote_info.get("Producto", "")).lower()
            if "sal " in prod or "sales " in prod or prod.startswith("sal"):
                stats['Categorias']['Sales'] += envases
            elif "tè " in prod or "te " in prod or "té " in prod or prod.startswith("te ") or prod.startswith("té "):
                stats['Categorias']['Tés'] += envases
            elif "pimienta" in prod:
                stats['Categorias']['Pimientas'] += envases
            elif prod == "":
                stats['Categorias']['Otros'] += envases
            else:
                stats['Categorias']['Blends'] += envases
                
        return stats
    except Exception as e:
        return stats

def registrar_pedido_preventa(vendedor_nombre, cliente_final, direccion, items_carrito, total_costo, total_venta):
    """Registra el pedido de preventa en la hoja Pedidos_B2B para que aparezca automáticamente en el ERP."""
    import json
    from datetime import datetime
    gc = get_connection()
    if not gc:
        return None
    try:
        sh = gc.open(SHEET_NAME)
        ws = sh.worksheet("Pedidos_B2B")
        now_dt = datetime.now()
        pedido_id = f"PREV-{now_dt.strftime('%y%m%d-%H%M%S')}"
        fecha_str = now_dt.strftime("%Y-%m-%d %H:%M")
        cliente_display = f"{cliente_final} (Vend: {vendedor_nombre} | Dir: {direccion})".strip()
        items_payload = []
        for it in items_carrito:
            items_payload.append({
                "nombre": it.get("nombre", ""),
                "cantidad": int(it.get("cantidad", 1)),
                "precioBase": float(it.get("costo", 0)),
                "precioFinal": float(it.get("precio_venta", it.get("costo", 0))),
                "canal": "Preventa",
                "vendedor": vendedor_nombre,
                "cliente_nombre": cliente_final
            })
        fila = [
            pedido_id,
            fecha_str,
            cliente_display,
            json.dumps(items_payload, ensure_ascii=False),
            str(total_venta),
            "Pendiente"
        ]
        ws.append_row(fila, value_input_option="USER_ENTERED")
        return pedido_id
    except Exception:
        return None


