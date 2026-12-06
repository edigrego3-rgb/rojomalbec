# modules/data_manager.py
import streamlit as st
import pandas as pd
import gspread
import time
from gspread.exceptions import APIError
from modules.conversions import convertir_a_base

def ejecutar_con_reintento(func, max_intentos=3, espera_inicial=2):
    """Ejecuta una función ante posibles límites de tasa de Google (Error 429) con retroceso exponencial."""
    for intento in range(max_intentos):
        try:
            return func()
        except APIError as e:
            err_str = str(e)
            if ("429" in err_str or "RESOURCE_EXHAUSTED" in err_str) and intento < max_intentos - 1:
                time.sleep(espera_inicial * (2 ** intento))
            else:
                raise e
        except Exception as e:
            err_str = str(e)
            if ("429" in err_str or "RESOURCE_EXHAUSTED" in err_str) and intento < max_intentos - 1:
                time.sleep(espera_inicial * (2 ** intento))
            else:
                raise e

# ============================================
# 2. GESTION DE DATOS Y LOGICA (GOOGLE SHEETS)
# ============================================

SHEET_NAME = "RojoMalbec DB"

FILES = {
    "ingredientes": {"cols": {"Id": float, "Nombre": str, "Unidad_Base": str, "Categoria": str, "Costo": float, "Ultimo_Proveedor": str}},
    "recetas":      {"cols": {
        "Id": float, "Nombre": str, "Codigo": str, "Base_g": float, "Gramaje_Venta": float, "Tecnica": str, 
        "Precio_Venta": float, "Precio_Mayorista": float, "PVP_Sugerido": float,
        "Margen_Fabrica_Pct": float, "Gastos_Fijos_Pct": float, "IIBB_Pct": float, "IVA_Pct": float,
        "Markup_Minorista": float, "Markup_Mayorista": float, "Markup_Revendedor": float,
        "Markup_Propio_Pct": float, "Descripcion": str, "Visible_B2B": str, "Archivada": str
    }},
    "recetas_det":  {"cols": {"Id_Receta": float, "Ingrediente": str, "Cantidad": float, "Unidad_Consumo": str}},
    "proveedores":  {"cols": {"Id": float, "Nombre": str, "CUIT": str}},
    "clientes":     {"cols": {"Id": float, "Nombre": str, "CUIT": str, "Direccion": str, "Localidad": str, "Telefono": str}},
    "stock_log":    {"cols": {"UUID": str, "Ingrediente": str, "Cantidad": float, "Unidad_Base": str, "Tipo_Movimiento": str, "Costo_Real": float, "Proveedor": str, "Lote_Proveedor": str, "Fecha_Vencimiento": str, "Fecha_Movimiento": str}},
    "lotes_produccion": {"cols": {"Lote_Produccion": str, "Id_Receta": float, "Producto": str, "Kilos_Producidos": float, "Cantidad_Envases": float, "Gramaje_Por_Envase": float, "Costo_Total_MateriaPrima": float, "Costo_Unitario_KG": float, "Fecha_Produccion": str}},
    "lotes_produccion_det": {"cols": {"Lote_Produccion": str, "Ingrediente": str, "Cantidad_Usada": float, "Unidad_Base": str, "Lote_Proveedor": str, "Fecha_Vencimiento": str}},
    "ventas": {"cols": {"UUID": str, "Remito_ID": str, "Lote_Produccion": str, "Cliente": str, "Forma_Pago": str, "Cantidad_Vendida_KG": float, "Precio_Venta_Unitario_KG": float, "Precio_Total": float, "Ganancia_Neta": float, "Fecha_Venta": str, "Vendedor": str, "Precio_Facturado_Cliente": float, "Comision_Vendedor": float, "Estado_Comision": str}},
    "gastos_fijos": {"cols": {"UUID": str, "Fecha": str, "Categoria": str, "Item": str, "Monto": float, "Periodicidad": str, "Notas": str}},
    "vendedores": {"cols": {"UUID": str, "Nombre": str, "Telefono": str, "Clave": str, "Activo": bool}},
    "Buzon_POS": {"cols": {"Fecha_Sincronizacion": str, "Payload_JSON": str, "Estado": str}},
    "Pedidos_B2B": {"cols": {"Pedido_ID": str, "Fecha": str, "Cliente": str, "Items_JSON": str, "Total": float, "Estado": str}},
    "Potenciales": {"cols": {"Nombre": str, "Telefono": str, "Origen": str, "Fecha_Alta": str}}
}

def get_connection():
    """Establece conexión con Google Sheets usando st.secrets"""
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
            err_msg = str(e)
            if "getaddrinfo failed" in err_msg or "NameResolutionError" in err_msg:
                st.error("📡 **Error de Conexión:** No se pudo conectar con los servidores de Google. Verificá tu conexión a internet o el estado de tu señal de red.")
            elif "RemoteDisconnected" in err_msg:
                st.error("🔌 **Error de Red:** La conexión fue cerrada repentinamente por el servidor. Puede ser un micro-corte de internet.")
            else:
                st.error(f"❌ **Error de Conexión:** {e}")
            return None
    return st.session_state["gsheets_conn"]

@st.cache_resource(ttl=3600)
def get_cached_spreadsheet():
    """Abre y cachea la instancia del Spreadsheet para evitar abrirlo en cada petición individual."""
    gc = get_connection()
    if not gc:
        return None
    try:
        return gc.open(SHEET_NAME)
    except Exception:
        return None

def get_worksheet(gc, tab_name):
    """Obtiene una hoja de trabajo específica, creándola si no existe"""
    try:
        sh = get_cached_spreadsheet()
        if sh is None:
            sh = gc.open(SHEET_NAME)
        try:
            return sh.worksheet(tab_name)
        except gspread.exceptions.WorksheetNotFound:
            # Crear si no existe
            return sh.add_worksheet(title=tab_name, rows=100, cols=20)
    except Exception as e:
        err_msg = str(e)
        if "getaddrinfo failed" in err_msg or "NameResolutionError" in err_msg:
            st.error("📡 **Error de Red:** No se pudieron descargar los datos de la nube. Verificá si tenés internet activo.")
        else:
            st.error(f"Error abriendo hoja {SHEET_NAME}: {e}")
        return None

def parse_raw_values_to_df(raw_data, key):
    """Convierte matriz de celdas crudas al DataFrame con esquema oficial."""
    cols_schema = FILES[key]["cols"]
    if not raw_data:
        return pd.DataFrame(columns=cols_schema.keys())
        
    headers = [str(h).strip() for h in raw_data[0]]
    n_cols = len(headers)
    norm_rows = [(list(r) + [""] * (n_cols - len(r)))[:n_cols] for r in raw_data[1:]]
    df = pd.DataFrame(norm_rows, columns=headers)
    
    df_final = pd.DataFrame()
    for col, dtype in cols_schema.items():
        if col in df.columns:
            series = df[col].copy()
            if dtype in [float, int]:
                series = series.astype(str).str.replace(',', '.', regex=False).str.strip()
                df_final[col] = pd.to_numeric(series, errors='coerce').fillna(0.0).astype(float).round(4)
            else:
                df_final[col] = series.fillna("").astype(str).str.strip()
        else:
            defaults = {
                "Margen_Fabrica_Pct": 43.0,
                "Gastos_Fijos_Pct": 35.0,
                "IIBB_Pct": 3.5,
                "IVA_Pct": 21.0,
                "Markup_Minorista": 65.0,
                "Markup_Mayorista": 25.0,
                "Markup_Revendedor": 50.0,
                "Markup_Propio_Pct": 0.0
            }
            if col in defaults:
                df_final[col] = defaults[col]
            else:
                df_final[col] = 0.0 if dtype in [float, int] else ""

    if key == "recetas" and not df_final.empty and "Id" in df_final.columns:
        df_final["Id"] = pd.to_numeric(df_final["Id"], errors='coerce').fillna(0)
        df_final = df_final.sort_values("Id").drop_duplicates("Id", keep='last')

    return df_final

def load_data(key):
    """Carga siempre fresca de una hoja individual (sin caché) con reintento ante 429."""
    gc = get_connection()
    if not gc:
        return pd.DataFrame(columns=FILES[key]["cols"].keys())
    
    ws = get_worksheet(gc, key)
    if not ws:
        return pd.DataFrame(columns=FILES[key]["cols"].keys())
        
    try:
        raw_data = ejecutar_con_reintento(lambda: ws.get_all_values())
        return parse_raw_values_to_df(raw_data, key)
    except Exception as e:
        return pd.DataFrame(columns=FILES[key]["cols"].keys())

def save_data(key, df):
    """Guardado seguro: primero escribe los datos y recorta sobrantes (sin ws.clear que deje la hoja vacía)."""
    # 0. Asegurar Esquema antes de Guardar
    if key in FILES:
        for col, dtype in FILES[key]["cols"].items():
            if col not in df.columns:
                df[col] = pd.Series(dtype=dtype).fillna(0.0 if dtype in [float, int] else "")
            try:
                if dtype in [float, int]:
                    df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0.0).astype(dtype)
                else:
                    df[col] = df[col].astype(dtype)
            except:
                pass

    # 1. Actualizar estado local (optimistic update)
    st.session_state[key] = df
    
    # 2. Actualizar Google Sheets
    gc = get_connection()
    if gc:
        ws = get_worksheet(gc, key)
        if ws:
            try:
                df_to_upload = df.copy().fillna("")
                official_cols = list(FILES[key]["cols"].keys())
                df_to_upload = df_to_upload[official_cols]

                data_list = [df_to_upload.columns.values.tolist()] + df_to_upload.values.tolist()
                filas_totales = len(data_list)

                def _escribir_y_ajustar():
                    ws.update(data_list, value_input_option='RAW')
                    min_filas = max(filas_totales, 50)
                    if ws.row_count > min_filas:
                        try:
                            ws.resize(rows=min_filas)
                        except Exception:
                            pass

                ejecutar_con_reintento(_escribir_y_ajustar)
                
            except Exception as e:
                st.error(f"Error guardando {key} en Cloud: {e}")

def init_data():
    """Carga inicial optimizada: lee todas las hojas en una única llamada batch a Google Sheets."""
    if "data_loaded" not in st.session_state:
        with st.spinner('Conectando a la nube y descargando datos...'):
            gc = get_connection()
            if not gc:
                for k in FILES.keys():
                    st.session_state[k] = pd.DataFrame(columns=FILES[k]["cols"].keys())
                st.session_state["data_loaded"] = True
                return

            sh = get_cached_spreadsheet()
            if sh is None:
                sh = gc.open(SHEET_NAME)
                
            keys = list(FILES.keys())
            
            try:
                # Leer la hoja completa sin límite artificial de 500 filas (recetas_det/stock_log superan 500)
                ranges = [f"'{k}'" for k in keys]
                batch_res = ejecutar_con_reintento(lambda: sh.values_batch_get(ranges))
                value_ranges = batch_res.get('valueRanges', [])
                
                for k, vr in zip(keys, value_ranges):
                    values = vr.get('values', [])
                    st.session_state[k] = parse_raw_values_to_df(values, k)
                    
            except Exception as e:
                for k in keys:
                    st.session_state[k] = load_data(k)
                    
            st.session_state["data_loaded"] = True

def get_df(key): 
    return st.session_state[key]


def normalizar_nombre_clave(texto):
    """Normaliza un nombre de producto quitando tildes, diéresis y espacios extra para cruzar tablas."""
    import unicodedata
    if texto is None:
        return ""
    s = str(texto).strip().lower().replace("&", " y ")
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    return " ".join(s.split())


RECETA_CATEGORIAS_ORDEN = [
    "🧂 Sales",
    "🌿 Blends",
    "🌶️ Pimientas",
    "🍵 Tés",
    "🍹 Mocktails",
]
RECETA_CAT_ORDER_MAP = {cat: idx for idx, cat in enumerate(RECETA_CATEGORIAS_ORDEN, start=1)}


def es_receta_archivada(valor_archivada):
    """Indica si el campo Archivada de RojoMalbec DB marca la receta como inactiva."""
    return str(valor_archivada).strip().lower() in {"true", "1", "si", "sí", "verdadero"}


def clasificar_categoria_receta(nombre_producto):
    """Clasifica una receta en Sales, Blends, Pimientas, Tés o Mocktails por palabra exacta."""
    import re
    norm = normalizar_nombre_clave(nombre_producto)
    norm_palabras = re.sub(r"[:\-_/.,()]+", " ", norm)
    tokens = norm_palabras.split()
    if not tokens:
        return "🌿 Blends"
    if "sal" in tokens or any(k in norm_palabras for k in ("poulet", "svaneti", "esvanetian")):
        return "🧂 Sales"
    if "mocktail" in tokens or "mocktails" in tokens:
        return "🍹 Mocktails"
    if "pimienta" in tokens or "pimientas" in tokens:
        return "🌶️ Pimientas"
    if "te" in tokens or any(k in norm_palabras for k in ("rooibos", "karak", "pu erh", "zoco", "cacao y zest", "chai")):
        return "🍵 Tés"
    return "🌿 Blends"


def filtrar_y_ordenar_recetas(df_r, incluir_archivadas=False, categoria=None):
    """Filtra por archivo/categoría y ordena por línea comercial y nombre alfabético."""
    if df_r is None or df_r.empty:
        return df_r
    df = df_r.copy()
    if "Archivada" in df.columns and not incluir_archivadas:
        df = df[~df["Archivada"].apply(es_receta_archivada)]
    if df.empty:
        return df
    df["_cat_orden_tmp"] = df["Nombre"].apply(clasificar_categoria_receta)
    if categoria and categoria not in ("Todas", "all"):
        df = df[df["_cat_orden_tmp"] == categoria]
    if df.empty:
        return df.drop(columns=["_cat_orden_tmp"])
    df["_cat_idx_tmp"] = df["_cat_orden_tmp"].map(lambda c: RECETA_CAT_ORDER_MAP.get(c, 99))
    df["_nom_sort_tmp"] = df["Nombre"].apply(normalizar_nombre_clave)
    df = df.sort_values(["_cat_idx_tmp", "_nom_sort_tmp"], ascending=[True, True]).drop(
        columns=["_cat_orden_tmp", "_cat_idx_tmp", "_nom_sort_tmp"]
    )
    return df.reset_index(drop=True)


def _to_float_safe(val, default=0.0):
    if val is None or pd.isna(val):
        return default
    try:
        return float(str(val).replace(",", ".").strip() or default)
    except Exception:
        return default


def construir_indice_recetas(df_r):
    """Devuelve diccionarios de búsqueda rápida de recetas por Id y por nombre normalizado."""
    por_id = {}
    por_nombre = {}
    if df_r is None or df_r.empty:
        return por_id, por_nombre
    for _, r in df_r.iterrows():
        rec_d = r.to_dict()
        rid_str = str(int(_to_float_safe(rec_d.get("Id", 0)))) if _to_float_safe(rec_d.get("Id", 0)) > 0 else str(rec_d.get("Id", "")).strip()
        nom_norm = normalizar_nombre_clave(rec_d.get("Nombre", ""))
        if rid_str:
            por_id[rid_str] = rec_d
        if nom_norm:
            por_nombre[nom_norm] = rec_d
    return por_id, por_nombre


def calcular_lotes_terminados_disponibles(df_lp, df_v, df_r=None, incluir_archivados=False):
    """
    Calcula el stock real disponible de cada lote de producción terminado (Kilos_Producidos - Ventas),
    vinculando primero por Id_Receta y luego por nombre normalizado, evitando errores de coma flotante.
    """
    if df_lp is None or df_lp.empty:
        return pd.DataFrame()

    por_id, por_nombre = construir_indice_recetas(df_r)

    ventas_por_lote = {}
    if df_v is not None and not df_v.empty and "Lote_Produccion" in df_v.columns:
        for _, rv in df_v.iterrows():
            l_cod = str(rv.get("Lote_Produccion", "")).strip()
            if l_cod:
                ventas_por_lote[l_cod] = ventas_por_lote.get(l_cod, 0.0) + _to_float_safe(rv.get("Cantidad_Vendida_KG", 0.0))

    filas = []
    for _, row in df_lp.iterrows():
        lote_cod = str(row.get("Lote_Produccion", "")).strip()
        rid_raw = row.get("Id_Receta", "")
        rid_num = int(_to_float_safe(rid_raw, 0))
        rid_str = str(rid_num) if rid_num > 0 else str(rid_raw).strip()
        prod_raw = str(row.get("Producto", "")).strip()
        prod_norm = normalizar_nombre_clave(prod_raw)

        rec_match = por_id.get(rid_str) if rid_str else None
        if rec_match is None and prod_norm:
            rec_match = por_nombre.get(prod_norm)

        es_archivada = False
        nombre_oficial = " ".join(prod_raw.split())
        gramaje_receta = 0.0
        if rec_match is not None:
            es_archivada = str(rec_match.get("Archivada", "")).strip().lower() == "true"
            nombre_oficial = str(rec_match.get("Nombre", nombre_oficial)).strip()
            gramaje_receta = _to_float_safe(rec_match.get("Gramaje_Venta", 0.0))
            if rid_str == "" or rid_str == "0":
                rid_num = int(_to_float_safe(rec_match.get("Id", 0)))
                rid_str = str(rid_num) if rid_num > 0 else ""

        if not incluir_archivados and es_archivada:
            continue

        kg_prod = _to_float_safe(row.get("Kilos_Producidos", 0.0))
        kg_vend = ventas_por_lote.get(lote_cod, 0.0)
        kg_disp = max(0.0, kg_prod - kg_vend)
        gram_lote = _to_float_safe(row.get("Gramaje_Por_Envase", 0.0))
        gram_eff = gram_lote if gram_lote > 0 else (gramaje_receta if gramaje_receta > 0 else 100.0)
        env_disp = int(((kg_disp * 1000.0) + 1e-6) / gram_eff) if (gram_eff > 0 and kg_disp > 0.0005) else 0

        filas.append({
            "Lote_Produccion": lote_cod,
            "Id_Receta": rid_str,
            "Producto": nombre_oficial,
            "Producto_Raw": prod_raw,
            "Fecha_Produccion": str(row.get("Fecha_Produccion", "")).strip(),
            "Kilos_Producidos": kg_prod,
            "KG_Vendidos": kg_vend,
            "KG_Disponibles": kg_disp,
            "Gramaje_Por_Envase": gram_eff,
            "Envases_Disponibles": env_disp,
            "Costo_Unitario_KG": _to_float_safe(row.get("Costo_Unitario_KG", 0.0)),
            "Archivada": es_archivada,
        })

    return pd.DataFrame(filas)


def descontar_ventas_fifo_lotes(
    nombre_producto,
    id_receta,
    cantidad_envases,
    df_lotes_disp,
    df_r,
    precio_unit_cliente,
    cliente="Mostrador",
    forma_pago="Efectivo",
    vendedor="Rojo Malbec (Directo)",
    remito_id="",
    fecha_venta=None,
    precio_base_rm_unit=None,
    estado_comision=None,
    allow_overdraw=True,
    gramaje_fallback=100.0,
):
    """
    Construye las filas de venta descontando en orden FIFO sobre `df_lotes_disp` (mutando KG_Disponibles
    in-place para soportar múltiples ítems en el mismo batch sin doble descuento del mismo lote).
    """
    import uuid
    from datetime import datetime

    if fecha_venta is None:
        fecha_venta = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if precio_base_rm_unit is None:
        precio_base_rm_unit = float(precio_unit_cliente)
    if estado_comision is None:
        estado_comision = "Pagada" if vendedor == "Rojo Malbec (Directo)" else "Pendiente"

    rid_str = str(int(_to_float_safe(id_receta, 0))) if _to_float_safe(id_receta, 0) > 0 else str(id_receta or "").strip()
    nom_norm = normalizar_nombre_clave(nombre_producto)

    # Resolver gramaje oficial desde receta si existe
    gram_default = _to_float_safe(gramaje_fallback, 100.0)
    if df_r is not None and not df_r.empty:
        por_id, por_nom = construir_indice_recetas(df_r)
        rec_row = por_id.get(rid_str)
        if rec_row is None:
            rec_row = por_nom.get(nom_norm)
        if rec_row is not None:
            g_rec = _to_float_safe(rec_row.get("Gramaje_Venta", 0.0))
            if g_rec > 0:
                gram_default = g_rec

    lotes_match = pd.DataFrame()
    if df_lotes_disp is not None and not df_lotes_disp.empty:
        if rid_str:
            lotes_match = df_lotes_disp[df_lotes_disp["Id_Receta"].astype(str) == rid_str]
        if lotes_match.empty and nom_norm:
            lotes_match = df_lotes_disp[df_lotes_disp["Producto"].apply(normalizar_nombre_clave) == nom_norm]

    lotes_match = lotes_match.copy()
    if not lotes_match.empty:
        lotes_match["_f_dt"] = pd.to_datetime(lotes_match["Fecha_Produccion"], errors="coerce")
        lotes_match = lotes_match.sort_values(["_f_dt", "Lote_Produccion"])

    env_restantes = int(max(0, cantidad_envases))
    nuevas_filas = []

    if env_restantes <= 0:
        return nuevas_filas

    # 1) Consumir FIFO de lotes con saldo positivo
    for idx_l, l_row in lotes_match.iterrows():
        if env_restantes <= 0:
            break
        gram_l = _to_float_safe(l_row.get("Gramaje_Por_Envase", gram_default), gram_default)
        if gram_l <= 0:
            gram_l = gram_default
        kg_disp = _to_float_safe(df_lotes_disp.at[idx_l, "KG_Disponibles"], 0.0)
        env_disp = int(((kg_disp * 1000.0) + 1e-6) / gram_l) if (gram_l > 0 and kg_disp > 0.0005) else 0
        if env_disp <= 0:
            continue

        tomar_env = min(env_restantes, env_disp)
        kg_tomar = min(kg_disp, (tomar_env * gram_l) / 1000.0) if tomar_env == env_disp and (tomar_env * gram_l / 1000.0) > kg_disp else (tomar_env * gram_l) / 1000.0
        df_lotes_disp.at[idx_l, "KG_Disponibles"] = max(0.0, kg_disp - kg_tomar)
        df_lotes_disp.at[idx_l, "Envases_Disponibles"] = max(0, env_disp - tomar_env)
        env_restantes -= tomar_env

        sub_rm = float(precio_base_rm_unit) * tomar_env
        fact_cli = float(precio_unit_cliente) * tomar_env
        comision = max(0.0, fact_cli - sub_rm) if vendedor not in ("Rojo Malbec (Directo)", "Feria", "B2B POS", "Ajuste Stock (Regalo)", "Ajuste Stock (Descarte)") else 0.0
        costo_kg = _to_float_safe(l_row.get("Costo_Unitario_KG", 0.0))
        ganancia = sub_rm - (costo_kg * kg_tomar)
        p_unit_kg = (sub_rm / kg_tomar) if kg_tomar > 0 else 0.0

        nuevas_filas.append({
            "UUID": str(uuid.uuid4()),
            "Remito_ID": remito_id,
            "Lote_Produccion": str(l_row["Lote_Produccion"]),
            "Cliente": cliente,
            "Forma_Pago": forma_pago,
            "Cantidad_Vendida_KG": round(float(kg_tomar), 4),
            "Precio_Venta_Unitario_KG": round(float(p_unit_kg), 4),
            "Precio_Total": round(float(sub_rm), 2),
            "Ganancia_Neta": round(float(ganancia), 2),
            "Fecha_Venta": fecha_venta,
            "Vendedor": vendedor,
            "Precio_Facturado_Cliente": round(float(fact_cli), 2),
            "Comision_Vendedor": round(float(comision), 2),
            "Estado_Comision": estado_comision,
        })

    # 2) Remanente si la venta/ajuste superó el saldo en lotes
    if env_restantes > 0 and allow_overdraw:
        if not lotes_match.empty:
            ult = lotes_match.iloc[-1]
            lote_ref = str(ult["Lote_Produccion"])
            gram_l = _to_float_safe(ult.get("Gramaje_Por_Envase", gram_default), gram_default)
            costo_kg = _to_float_safe(ult.get("Costo_Unitario_KG", 0.0))
        else:
            lote_ref = f"SIN-LOTE: {nombre_producto}"
            gram_l = gram_default
            costo_kg = 0.0

        kg_rem = (env_restantes * gram_l) / 1000.0
        sub_rm = float(precio_base_rm_unit) * env_restantes
        fact_cli = float(precio_unit_cliente) * env_restantes
        comision = max(0.0, fact_cli - sub_rm) if vendedor not in ("Rojo Malbec (Directo)", "Feria", "B2B POS", "Ajuste Stock (Regalo)", "Ajuste Stock (Descarte)") else 0.0
        ganancia = sub_rm - (costo_kg * kg_rem)
        p_unit_kg = (sub_rm / kg_rem) if kg_rem > 0 else 0.0

        nuevas_filas.append({
            "UUID": str(uuid.uuid4()),
            "Remito_ID": remito_id,
            "Lote_Produccion": lote_ref,
            "Cliente": cliente,
            "Forma_Pago": forma_pago,
            "Cantidad_Vendida_KG": round(float(kg_rem), 4),
            "Precio_Venta_Unitario_KG": round(float(p_unit_kg), 4),
            "Precio_Total": round(float(sub_rm), 2),
            "Ganancia_Neta": round(float(ganancia), 2),
            "Fecha_Venta": fecha_venta,
            "Vendedor": vendedor,
            "Precio_Facturado_Cliente": round(float(fact_cli), 2),
            "Comision_Vendedor": round(float(comision), 2),
            "Estado_Comision": estado_comision,
        })

    return nuevas_filas

# --- LÓGICA DE NEGOCIO (Sin Cambios) ---

def calcular_stock_actual(df_stock_log, df_ingredientes):
    """Calcula Stock Actual y Costo Promedio Ponderado (CPP)."""
    
    if df_stock_log.empty:
        df_final = df_ingredientes[['Nombre', 'Unidad_Base']].rename(columns={'Nombre': 'Ingrediente'})
        df_final['Stock_Actual'] = 0.0
        df_final['Costo_Ponderado'] = 0.0
        return df_final

    # --- NUEVO MOTOR DE CÁLCULO: ÚLTIMO PRECIO FIJO (INGREDIENTE DIRECTO) ---
    # En este modelo, el Costo NO se calcula desde el Log.
    # El Costo es un atributo del Ingrediente (df_ingredientes['Costo']).
    # El Stock Log solo se usa para calcular la CANTIDAD actual.
    
    # 1. Calcular Cantidades (Sumar Entradas/Salidas)
    # Agrupamos por ingrediente y sumamos cantidad
    if not df_stock_log.empty:
        stock_sums = df_stock_log.groupby("Ingrediente")["Cantidad"].sum().to_dict()
    else:
        stock_sums = {}

    # 2. Construir DataFrame Resultado usando df_ingredientes como base maestra
    results = []
    
    for _, row in df_ingredientes.iterrows():
        ing = row['Nombre']
        unidad_base = row['Unidad_Base']
        costo_fijo = float(row.get('Costo', 0.0)) # El precio maestro
        
        qty_final = stock_sums.get(ing, 0.0)
        
        # Corrección de errores de punto flotante
        if abs(qty_final) < 0.0001:
            qty_final = 0.0
            
        # El "Costo Ponderado" para el reporte ahora es simplemente el Costo Fijo
        results.append({
            'Ingrediente': ing,
            'Unidad_Base': unidad_base,
            'Stock_Actual': round(qty_final, 3),
            'Costo_Ponderado': round(costo_fijo, 4), 
            'Proveedor': row.get('Ultimo_Proveedor', 'N/A'),
            'Total_Qty_In': qty_final # Mantener compatibilidad pero ya no se usa para ponderar
        })

    df_stock_final = pd.DataFrame(results)
    
    return df_stock_final[['Ingrediente', 'Unidad_Base', 'Stock_Actual', 'Costo_Ponderado', 'Proveedor', 'Total_Qty_In']]

def calcular_stock_por_lote(df_stock_log, df_ingredientes):
    """
    Calcula el stock remanente desglosado por cada entrada (lote/vencimiento).
    Usa una lógica FIFO simple para consumir las entradas con las salidas.
    """
    if df_stock_log.empty:
        return pd.DataFrame()

    # 1. Preparar datos
    df = df_stock_log.copy()
    df['Fecha_Movimiento'] = pd.to_datetime(df['Fecha_Movimiento'], errors='coerce')
    df = df.sort_values(['Ingrediente', 'Fecha_Movimiento', 'UUID'])

    # 2. Separar Entradas y Salidas
    entradas = df[df['Cantidad'] > 0].copy()
    salidas = df[df['Cantidad'] < 0].copy()
    
    # Columna para registrar cuánto queda de cada entrada
    entradas['Stock_Remanente'] = entradas['Cantidad']

    # 3. Consumir entradas con salidas (FIFO por ingrediente)
    for ingrediente in salidas['Ingrediente'].unique():
        ing_salidas = salidas[salidas['Ingrediente'] == ingrediente]
        ing_entradas = entradas[entradas['Ingrediente'] == ingrediente]
        
        total_a_descontar = abs(ing_salidas['Cantidad'].sum())
        
        for idx in ing_entradas.index:
            if total_a_descontar <= 0:
                break
            
            disponible = entradas.at[idx, 'Stock_Remanente']
            if disponible <= total_a_descontar:
                total_a_descontar -= disponible
                entradas.at[idx, 'Stock_Remanente'] = 0.0
            else:
                entradas.at[idx, 'Stock_Remanente'] = disponible - total_a_descontar
                total_a_descontar = 0.0

    # 4. Filtrar solo entradas con stock remanente > 0
    df_res = entradas[entradas['Stock_Remanente'] > 0.001].copy()
    
    # 5. Enriquecer con Precio Maestro y Proveedor (opcional, ya lo tiene el log pero df_i es la verdad actual)
    # Sin embargo, el log tiene el proveedor original de esa compra, lo cual es mejor para trazabilidad.
    
    # Unir con Unidad_Base de ingredientes
    df_res = df_res.merge(df_ingredientes[['Nombre', 'Costo', 'Ultimo_Proveedor']], left_on='Ingrediente', right_on='Nombre', how='left')
    
    # El precio unitario para valorizar es el Costo Fijo actual
    df_res['Precio_Unitario'] = df_res['Costo']
    df_res['Valor_Total'] = df_res['Stock_Remanente'] * df_res['Precio_Unitario']
    
    # Renombrar para claridad
    df_res = df_res.rename(columns={
        'Stock_Remanente': 'Cantidad_Stock',
        'Lote_Proveedor': 'Lote_Factura',
        'Ultimo_Proveedor': 'Proveedor_Maestro'
    })
    
    # Limpiar columnas
    cols_ok = ['Ingrediente', 'Unidad_Base', 'Cantidad_Stock', 'Precio_Unitario', 'Valor_Total', 'Lote_Factura', 'Fecha_Vencimiento', 'Fecha_Movimiento']
    return df_res[cols_ok].sort_values(['Ingrediente', 'Fecha_Vencimiento'])


_PROVEEDORES_VACIOS = {"", "nan", "none", "null", "n/a", "na", "-"}


def _limpiar_proveedor(valor):
    """Devuelve el nombre de proveedor limpio o cadena vacía si no es válido."""
    if valor is None:
        return ""
    txt = str(valor).strip()
    if txt.lower() in _PROVEEDORES_VACIOS:
        return ""
    return txt


def _normalizar_id_receta(val):
    """Normaliza IDs numéricos/texto (ej. 13 y 13.0) para cruzar recetas sin descalces."""
    if val is None:
        return ""
    txt = str(val).strip()
    if not txt or txt.lower() in {"nan", "none"}:
        return ""
    try:
        f = float(txt.replace(",", "."))
        if f.is_integer():
            return str(int(f))
        return f"{f:.4f}".rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return txt


def _resolver_proveedores_ingredientes(df_stock_log, df_ingredientes):
    """Construye un mapa {clave_ingrediente: proveedor} usando maestro y respaldo en compras."""
    mapa = {}
    if df_ingredientes is not None and not df_ingredientes.empty:
        for _, row in df_ingredientes.iterrows():
            clave = normalizar_nombre_clave(row.get("Nombre", ""))
            prov = _limpiar_proveedor(row.get("Ultimo_Proveedor", ""))
            if clave and prov:
                mapa[clave] = prov

    if (
        df_stock_log is not None
        and not df_stock_log.empty
        and "Ingrediente" in df_stock_log.columns
        and "Proveedor" in df_stock_log.columns
    ):
        df_ent = df_stock_log.copy()
        if "Tipo_Movimiento" in df_ent.columns:
            df_ent = df_ent[df_ent["Tipo_Movimiento"].astype(str).str.upper().str.strip() == "ENTRADA"]
        if "Fecha_Movimiento" in df_ent.columns:
            df_ent = df_ent.sort_values("Fecha_Movimiento", ascending=False)
        for _, row in df_ent.iterrows():
            clave = normalizar_nombre_clave(row.get("Ingrediente", ""))
            if not clave or clave in mapa:
                continue
            prov = _limpiar_proveedor(row.get("Proveedor", ""))
            if prov:
                mapa[clave] = prov

    return mapa


def _mapa_recetas_activas_por_ingrediente(df_recetas, df_recetas_det):
    """Mapea cada ingrediente (clave normalizada) hacia la lista de recetas activas donde interviene."""
    if df_recetas is None or df_recetas.empty or df_recetas_det is None or df_recetas_det.empty:
        return {}, False

    activas_por_id = {}
    for _, row in df_recetas.iterrows():
        if es_receta_archivada(row.get("Archivada", "")):
            continue
        rid = _normalizar_id_receta(row.get("Id", ""))
        nombre = str(row.get("Nombre", "")).strip()
        if rid and nombre:
            activas_por_id[rid] = nombre

    uso_por_ing = {}
    for _, det in df_recetas_det.iterrows():
        rid = _normalizar_id_receta(det.get("Id_Receta", ""))
        rec_nombre = activas_por_id.get(rid)
        if not rec_nombre:
            continue
        clave_ing = normalizar_nombre_clave(det.get("Ingrediente", ""))
        if not clave_ing:
            continue
        uso_por_ing.setdefault(clave_ing, set()).add(rec_nombre)

    return {k: sorted(v) for k, v in uso_por_ing.items()}, True


def calcular_lista_reposicion(
    df_stock_log,
    df_ingredientes,
    df_recetas=None,
    df_recetas_det=None,
    tope_peso_vol=300.0,
    tope_unidades=50.0,
    solo_recetas_activas=True,
    incluir_sin_stock=True,
):
    """Devuelve ingredientes cuyo stock actual está por debajo del tope configurado, listos para compra."""
    cols = [
        "Proveedor",
        "Estado",
        "Ingrediente",
        "Stock_Actual",
        "Unidad",
        "Tope_Minimo",
        "Faltante_Tope",
        "Costo_Unitario",
        "Costo_Comercial",
        "Unidad_Comercial",
        "Usa_En_Recetas_Activas",
        "Recetas_Activas",
        "Prioridad_Orden",
    ]
    if df_ingredientes is None or df_ingredientes.empty:
        return pd.DataFrame(columns=cols)

    df_sl_safe = df_stock_log if df_stock_log is not None else pd.DataFrame(columns=FILES["stock_log"]["cols"].keys())
    df_stock = calcular_stock_actual(df_sl_safe, df_ingredientes)
    if df_stock.empty:
        return pd.DataFrame(columns=cols)

    mapa_prov = _resolver_proveedores_ingredientes(df_sl_safe, df_ingredientes)
    mapa_recetas, tiene_recetas = _mapa_recetas_activas_por_ingrediente(df_recetas, df_recetas_det)

    peso_units = {"g", "gr", "grs", "gramo", "gramos", "kg", "kgs", "kilo", "kilos"}
    vol_units = {"ml", "cc", "cm3", "mls", "lt", "lts", "litro", "litros"}

    filas = []
    for _, row in df_stock.iterrows():
        ing = str(row.get("Ingrediente", "")).strip()
        if not ing:
            continue
        clave = normalizar_nombre_clave(ing)
        unidad_raw = str(row.get("Unidad_Base", "")).strip().lower()
        stock_raw = float(row.get("Stock_Actual", 0.0) or 0.0)
        costo_base = float(row.get("Costo_Ponderado", 0.0) or 0.0)

        if unidad_raw in peso_units:
            unidad_comp = "g"
            stock_comp = convertir_a_base(stock_raw, "kg" if unidad_raw.startswith("k") else "g")
            tope = float(tope_peso_vol)
            u_comm = "kg"
            c_comm = costo_base / 1000.0 if unidad_raw.startswith("k") else costo_base * 1000.0
        elif unidad_raw in vol_units:
            unidad_comp = "ml"
            stock_comp = convertir_a_base(stock_raw, "lt" if unidad_raw.startswith("l") else "ml")
            tope = float(tope_peso_vol)
            u_comm = "lt"
            c_comm = costo_base / 1000.0 if unidad_raw.startswith("l") else costo_base * 1000.0
        else:
            unidad_comp = "unidades"
            stock_comp = stock_raw
            tope = float(tope_unidades)
            u_comm = "u"
            c_comm = costo_base

        stock_comp = round(stock_comp, 3)
        if stock_comp >= tope:
            continue

        es_sin_stock = stock_comp <= 0
        if es_sin_stock and not incluir_sin_stock:
            continue

        recetas_uso = mapa_recetas.get(clave, [])
        usa_activas = bool(recetas_uso)
        if solo_recetas_activas and tiene_recetas and not usa_activas:
            continue

        prov = mapa_prov.get(clave) or "Sin proveedor asignado"
        estado = "🔴 Sin stock / Negativo" if es_sin_stock else "🟡 Stock bajo"

        filas.append({
            "Proveedor": prov,
            "Estado": estado,
            "Ingrediente": ing,
            "Stock_Actual": stock_comp,
            "Unidad": unidad_comp,
            "Tope_Minimo": round(tope, 1),
            "Faltante_Tope": round(max(0.0, tope - stock_comp), 2),
            "Costo_Unitario": round(costo_base, 4),
            "Costo_Comercial": round(c_comm, 2),
            "Unidad_Comercial": u_comm,
            "Usa_En_Recetas_Activas": usa_activas,
            "Recetas_Activas": ", ".join(recetas_uso) if recetas_uso else "Sin receta activa",
            "Prioridad_Orden": 0 if es_sin_stock else 1,
            "_es_sin_prov": 1 if prov == "Sin proveedor asignado" else 0,
        })

    if not filas:
        return pd.DataFrame(columns=cols)

    df_out = pd.DataFrame(filas).sort_values(
        by=["_es_sin_prov", "Proveedor", "Prioridad_Orden", "Stock_Actual", "Ingrediente"],
        ascending=[True, True, True, True, True],
    )
    return df_out[cols].reset_index(drop=True)


def generar_mensaje_pedido_proveedor(proveedor, ingredientes):
    """Genera texto limpio listo para copiar y enviar por WhatsApp al proveedor."""
    items = [str(i).strip() for i in ingredientes if str(i).strip()]
    if not items:
        return ""
    if proveedor == "Produccion Propia":
        encabezado = "Lista de reposición / producción propia (Rojo Malbec):"
    elif proveedor == "Sin proveedor asignado":
        encabezado = "Ingredientes pendientes de asignar proveedor y reponer:"
    else:
        encabezado = f"Hola {proveedor}, ¿cómo estás? Te paso pedido de reposición para Rojo Malbec:"
    cuerpo = "\n".join(f"- {nom}" for nom in items)
    return f"{encabezado}\n{cuerpo}"

def calculate_recipe_cost_per_kg(rid, df_r, df_rd, df_i, cpp_map_input):
    """Calcula el costo por kg de una receta específica usando un mapa de CPP (real o simulado)."""
    
    r_data = df_r[df_r["Id"] == rid].iloc[0]
    base_g = r_data["Base_g"]
    
    target_g = 1000.0 # Objetivo: calcular el costo de 1kg (1000g)
    if base_g == 0:
        return 0.0, pd.DataFrame(columns=['Ingrediente', 'Cantidad_BASE_SUMA', 'Costo_Unitario', 'Costo Estimado Total (CPP)'])
    
    factor = target_g / base_g
    detalles_base = df_rd[df_rd["Id_Receta"] == rid]
    
    costo_total_receta = 0.0
    detalles_costo = []
    
    for _, req in detalles_base.iterrows():
        ingrediente = req["Ingrediente"]
        unidad_receta = str(req["Unidad_Consumo"]).lower().strip()

        # Excluir packaging (unidades) del cálculo de costo MP, consistente con produccion.py
        if unidad_receta == 'unidades':
            continue

        cantidad_requerida = req["Cantidad"] * factor
        cantidad_base_suma = convertir_a_base(cantidad_requerida, unidad_receta)
        
        # Usar el CPP del mapa (puede ser real o simulado)
        costo_unitario_cpp = cpp_map_input.get(ingrediente, 0.0)
        costo_item = cantidad_base_suma * costo_unitario_cpp
        costo_total_receta += costo_item
        
        # Preparar detalle para el reporte
        unidad_base_stock = df_i[df_i["Nombre"] == ingrediente]["Unidad_Base"].iloc[0].lower()
        
        detalles_costo.append({
            'Ingrediente': ingrediente,
            'Cantidad_BASE_SUMA': cantidad_base_suma,
            'Costo_Unitario': costo_unitario_cpp,
            'Costo Estimado Total (CPP)': costo_item,
            'Unidad_Base_Stock': unidad_base_stock 
        })
        
    df_detalles = pd.DataFrame(detalles_costo)
    
    # Costo por KG es el Costo Total de los 1000g
    costo_unitario_kg = costo_total_receta / (target_g / 1000.0)
    
    return costo_unitario_kg, df_detalles

def consumir_stock_fifo(ingrediente, cantidad_requerida, df_stock_log):
    """
    Consume stock de un ingrediente usando FIFO y retorna el detalle de qué lotes se usaron.
    
    Args:
        ingrediente: Nombre del ingrediente
        cantidad_requerida: Cantidad a consumir (en unidad base)
        df_stock_log: DataFrame del stock_log actual
    
    Returns:
        list: Lista de diccionarios con {Lote_Proveedor, Cantidad_Usada, Fecha_Vencimiento}
    """
    if df_stock_log.empty:
        return []
    
    # Filtrar entradas de este ingrediente
    df = df_stock_log.copy()
    df['Fecha_Movimiento'] = pd.to_datetime(df['Fecha_Movimiento'], errors='coerce')
    df = df.sort_values(['Fecha_Movimiento'])
    
    # Separar entradas y salidas
    entradas = df[(df['Ingrediente'] == ingrediente) & (df['Cantidad'] > 0)].copy()
    salidas = df[(df['Ingrediente'] == ingrediente) & (df['Cantidad'] < 0)].copy()
    
    # Calcular stock remanente por lote
    entradas['Stock_Remanente'] = entradas['Cantidad']
    
    # Aplicar salidas anteriores
    total_salidas_previas = abs(salidas['Cantidad'].sum())
    for idx in entradas.index:
        if total_salidas_previas <= 0:
            break
        disponible = entradas.at[idx, 'Stock_Remanente']
        if disponible <= total_salidas_previas:
            total_salidas_previas -= disponible
            entradas.at[idx, 'Stock_Remanente'] = 0.0
        else:
            entradas.at[idx, 'Stock_Remanente'] = disponible - total_salidas_previas
            total_salidas_previas = 0.0
    
    # Ahora consumir la cantidad requerida y registrar de qué lotes sale
    lotes_usados = []
    restante = cantidad_requerida
    
    for idx in entradas.index:
        if restante <= 0:
            break
        
        disponible = entradas.at[idx, 'Stock_Remanente']
        if disponible <= 0:
            continue
            
        lote = entradas.at[idx, 'Lote_Proveedor']
        vencimiento = entradas.at[idx, 'Fecha_Vencimiento']
        unidad = entradas.at[idx, 'Unidad_Base']
        
        if disponible <= restante:
            # Usamos todo este lote
            lotes_usados.append({
                'Lote_Proveedor': lote,
                'Cantidad_Usada': disponible,
                'Unidad_Base': unidad,
                'Fecha_Vencimiento': vencimiento
            })
            restante -= disponible
        else:
            # Usamos parcialmente este lote
            lotes_usados.append({
                'Lote_Proveedor': lote,
                'Cantidad_Usada': restante,
                'Unidad_Base': unidad,
                'Fecha_Vencimiento': vencimiento
            })
            restante = 0
    
    return lotes_usados

def auto_generar_codigo(nombre):
    """
    Genera automáticamente un código de lote basado en el nombre de la receta.
    Patrón: 'L ' + Inicial primera palabra + primeras 3 letras de la segunda palabra significativa.
    Ejemplo: 'Sal Esvanetian' -> 'L SESV'
    """
    if not nombre or pd.isna(nombre):
        return "SINC"
        
    import re
    # Limpiar y separar palabras
    nombre = " ".join(str(nombre).strip().upper().split())
    if "TOMATE" in nombre and "PUERRO" in nombre:
        return "L TOMP"
    palabras = re.findall(r'\w+', nombre)
    
    if not palabras:
        return "SINC"
        
    # Palabras no significativas a ignorar
    ignore = ["DE", "DEL", "AL", "CON", "Y", "A", "LA", "LAS", "EL", "LOS", "TIPO"]
    significant = [p for p in palabras if p not in ignore]
    
    if not significant:
        # Si todas son ignoradas, usar la primera palabra original
        prefix = palabras[0][:4]
    elif len(significant) == 1:
        # Solo una palabra significativa
        prefix = significant[0][:4]
    elif len(significant) == 2:
        # Primera letra de la primera + primeras 3 de la segunda significativa
        prefix = significant[0][0] + significant[1][:3]
    elif len(significant) == 3:
        # Primera letra de la primera + primeras 2 de la segunda + primera de la tercera
        prefix = significant[0][0] + significant[1][:2] + significant[2][0]
    else:
        # 4 o más palabras significativas: inicial de cada una (hasta 4 letras)
        prefix = "".join([p[0] for p in significant[:4]])
        
    return f"L {prefix}".strip()

def prepare_inkjet_export(df_prod):
    """
    Genera el contenido de un archivo de texto (.txt) para la impresora Asjet.
    Formato:
    PRODUCTO: [NOMBRE]
    RNE: 04006325 - RNPA E/T.
    LOTE:[ID_LOTE]
    Elab: MM/YYYY
    Vto. MM/YYYY
    """
    if df_prod.empty:
        return ""
    
    import re
    lines = []
    for _, row in df_prod.iterrows():
        # 1. Obtener fecha (con fallbacks)
        fecha_dt = pd.to_datetime(row['Fecha_Produccion'], dayfirst=True, errors='coerce')
        if pd.isna(fecha_dt):
            match = re.search(r'[- ](\d{2})(\d{2})(\d{2})$', str(row['Lote_Produccion']))
            if match:
                yy, mm, dd = match.groups()
                try: fecha_dt = pd.to_datetime(f"20{yy}-{mm}-{dd}")
                except: fecha_dt = pd.Timestamp.now().normalize()
            else:
                fecha_dt = pd.Timestamp.now().normalize()
        
        venc_dt = fecha_dt + pd.DateOffset(months=12)
        
        # 2. Construir el bloque con el nombre arriba como título (Pedido por usuario)
        lines.append(f"--- {row['Producto']} ---")
        lines.append("RNE: 04006325 - RNPA E/T.")
        lines.append(f"LOTE:{row['Lote_Produccion']}")
        lines.append(f"Elab: {fecha_dt.strftime('%m/%Y')}")
        lines.append(f"Vto. {venc_dt.strftime('%m/%Y')}")
        lines.append("-" * 20) # Separador visual
        lines.append("") # Línea en blanco entre lotes
        
    return "\n".join(lines)

def append_data(key, df_new):
    if df_new.empty:
        return
        
    # 0. Asegurar Esquema
    if key in FILES:
        for col, dtype in FILES[key]["cols"].items():
            if col not in df_new.columns:
                df_new[col] = pd.Series(dtype=dtype).fillna(0.0 if dtype in [float, int] else "")
            try:
                if dtype in [float, int]:
                    df_new[col] = pd.to_numeric(df_new[col], errors='coerce').fillna(0.0).astype(dtype)
                else:
                    df_new[col] = df_new[col].astype(dtype)
            except:
                pass
                
    # 1. Actualizar estado local
    if key in st.session_state:
        st.session_state[key] = pd.concat([st.session_state[key], df_new], ignore_index=True)
    else:
        st.session_state[key] = df_new
        
    # 2. Insertar al final en Google Sheets con reintento ante 429 (Cero Riesgo de Pisado)
    gc = get_connection()
    if gc:
        ws = get_worksheet(gc, key)
        if ws:
            try:
                df_to_upload = df_new.copy().fillna("")
                official_cols = list(FILES[key]["cols"].keys())
                df_to_upload = df_to_upload[official_cols]
                
                data_list = df_to_upload.values.tolist()
                ejecutar_con_reintento(lambda: ws.append_rows(data_list, value_input_option='RAW'))
            except Exception as e:
                st.error(f"Error insertando fila en {key}: {e}")
