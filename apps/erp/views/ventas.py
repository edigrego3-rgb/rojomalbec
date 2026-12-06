import streamlit as st
import pandas as pd
import uuid
import io
import os
import json
from datetime import datetime

try:
    from fpdf import FPDF
except ImportError:
    FPDF = None
from modules.data_manager import (
    get_df,
    save_data,
    load_data,
    append_data,
    normalizar_nombre_clave,
    construir_indice_recetas,
    calcular_lotes_terminados_disponibles,
)
from modules.control_stock_visual import clasificar_familia_producto, clean_pdf_text as _clean_pdf_text

def _get_borradores_path():
    """Devuelve la ruta persistente del archivo de borradores de ventas."""
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    data_dir = os.path.join(base_dir, "data")
    os.makedirs(data_dir, exist_ok=True)
    return os.path.join(data_dir, "borradores_ventas.json")

def _load_borradores():
    """Lee el carrito activo y la lista de pedidos en espera desde el disco."""
    ruta = _get_borradores_path()
    default_data = {"activo": {}, "en_espera": []}
    if not os.path.exists(ruta):
        return default_data
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            data = json.load(f)
            if not isinstance(data, dict):
                return default_data
            if "activo" not in data or not isinstance(data["activo"], dict):
                data["activo"] = {}
            if "en_espera" not in data or not isinstance(data["en_espera"], list):
                data["en_espera"] = []
            return data
    except Exception:
        return default_data

def _save_borradores(data):
    """Guarda en disco el estado del carrito activo y los pedidos en espera."""
    ruta = _get_borradores_path()
    try:
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

def _guardar_carrito_activo(items, cliente="", vendedor="", forma_pago="", tipo_lista="Minorista"):
    """Actualiza únicamente el carrito activo en el archivo de borradores."""
    data = _load_borradores()
    if items:
        data["activo"] = {
            "items": items,
            "cliente": cliente,
            "vendedor": vendedor,
            "forma_pago": forma_pago,
            "tipo_lista": tipo_lista,
            "updated_at": datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        }
    else:
        data["activo"] = {}
    _save_borradores(data)

def _parse_float(val, default=0.0):
    if val is None or pd.isna(val):
        return default
    try:
        return float(str(val).replace(",", ".").strip())
    except Exception:
        return default

def _generar_remito_pdf_bytes(rem_id, cliente, fecha_corta, forma_pago, items_rem, total_facturado, df_lp, df_r):
    """Genera los bytes del PDF del Remito incluyendo P. Unitario, PVP Sugerido unitario y Cantidad Total."""
    if FPDF is None:
        return None
    pdf = FPDF()
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=15)

    # Encabezado
    pdf.set_font('Helvetica', 'B', 14)
    pdf.cell(190, 8, _clean_pdf_text('Andrea Vanina Garcia'), ln=True, align='C')
    pdf.set_font('Helvetica', 'B', 11)
    pdf.cell(190, 6, _clean_pdf_text('Rojo Malbec - Sales & Blends de Especias y Tes'), ln=True, align='C')
    pdf.set_font('Helvetica', '', 10)
    pdf.cell(190, 5, _clean_pdf_text('CUIT: 27-28101369-1 | RNE: 04006325'), ln=True, align='C')
    pdf.cell(190, 5, _clean_pdf_text('Ruta 14 s/n, CP. 5885, Los Hornillos - Cordoba'), ln=True, align='C')
    pdf.ln(5)

    # Info remito
    pdf.set_font('Helvetica', 'B', 12)
    pdf.cell(190, 8, _clean_pdf_text(f'Remito: {rem_id}'), ln=True)
    pdf.set_font('Helvetica', '', 11)
    pdf.cell(95, 6, _clean_pdf_text(f'Cliente: {cliente}'))
    pdf.cell(95, 6, _clean_pdf_text(f'Fecha: {fecha_corta}'), ln=True)
    pdf.cell(95, 6, _clean_pdf_text(f'Forma de Pago: {forma_pago}'), ln=True)
    pdf.ln(4)

    # Tabla header (190 mm total: 58 + 27 + 18 + 28 + 28 + 31)
    pdf.set_font('Helvetica', 'B', 8.5)
    pdf.set_fill_color(215, 215, 215)
    pdf.cell(58, 8, 'Producto', 1, 0, 'C', True)
    pdf.cell(27, 8, 'Cod. Barra', 1, 0, 'C', True)
    pdf.cell(18, 8, 'Cant.', 1, 0, 'C', True)
    pdf.cell(28, 8, 'P. Unitario', 1, 0, 'C', True)
    pdf.cell(28, 8, 'PVP Sug.', 1, 0, 'C', True)
    pdf.cell(31, 8, 'Subtotal', 1, 1, 'C', True)

    # Tabla body
    pdf.set_font('Helvetica', '', 8.5)
    total_envases_remito = 0

    for _, item in items_rem.iterrows():
        prod_name = str(item.get('Producto', ''))
        prod_name_limpio = " ".join(prod_name.lower().split())

        # Buscar Gramaje en df_lp para calcular envases
        lote_prod = str(item.get('Lote_Produccion', item.get('Lote', '')))
        df_lp_match = df_lp[df_lp['Lote_Produccion'] == lote_prod] if not df_lp.empty else pd.DataFrame()
        gramaje = 1000.0
        if not df_lp_match.empty:
            g_val = _parse_float(df_lp_match.iloc[0].get('Gramaje_Por_Envase', 0))
            if g_val > 0:
                gramaje = g_val

        # Buscar Código de Barras y PVP Sugerido en df_r
        df_r_match = df_r[df_r['Nombre'].apply(lambda x: " ".join(str(x).lower().split())) == prod_name_limpio] if not df_r.empty else pd.DataFrame()
        codigo_barra = ""
        pvp_sugerido = 0.0
        if not df_r_match.empty:
            r_row = df_r_match.iloc[0]
            c_val = r_row.get('Codigo', '')
            if pd.notna(c_val) and str(c_val).strip().lower() != 'nan':
                codigo_barra = str(c_val).strip()
            pvp_sugerido = _parse_float(r_row.get('PVP_Sugerido', 0))
            if pvp_sugerido <= 0:
                pvp_sugerido = _parse_float(r_row.get('Precio_Venta', 0))

        if not codigo_barra:
            codigo_barra = f"L {prod_name[:4].upper()}"

        kg_totales = _parse_float(item.get('Cantidad_Vendida_KG', item.get('Cant_KG', 0)))
        envases = int(round((kg_totales * 1000.0) / gramaje)) if gramaje > 0 else 0
        if envases <= 0:
            envases = 1
        total_envases_remito += envases

        total_importe = _parse_float(item.get('Precio_Facturado_Cliente', item.get('Precio_Total', item.get('Subtotal', 0))))
        p_unit = total_importe / envases if envases > 0 else total_importe
        if pvp_sugerido <= 0:
            pvp_sugerido = p_unit

        pdf.cell(58, 7, _clean_pdf_text(prod_name[:29]), 1)
        pdf.cell(27, 7, _clean_pdf_text(codigo_barra[:14]), 1, 0, 'C')
        pdf.cell(18, 7, f"{envases} un", 1, 0, 'C')
        pdf.cell(28, 7, f"$ {p_unit:,.2f}", 1, 0, 'R')
        pdf.cell(28, 7, f"$ {pvp_sugerido:,.2f}", 1, 0, 'R')
        pdf.cell(31, 7, f"$ {total_importe:,.2f}", 1, 1, 'R')

    # Fila de Totales (Cantidad Total de Envases + Monto Total)
    pdf.set_font('Helvetica', 'B', 9.5)
    pdf.set_fill_color(240, 240, 240)
    pdf.cell(85, 8, 'CANTIDAD TOTAL DE ENVASES', 1, 0, 'R', True)
    pdf.cell(18, 8, f"{total_envases_remito} un", 1, 0, 'C', True)
    pdf.cell(56, 8, 'TOTAL A PAGAR', 1, 0, 'R', True)
    pdf.cell(31, 8, f"$ {total_facturado:,.2f}", 1, 1, 'R', True)
    pdf.ln(10)

    # Firma
    pdf.set_font('Helvetica', '', 9)
    pdf.cell(95, 6, '________________________', 0, 0, 'C')
    pdf.cell(95, 6, '________________________', 0, 1, 'C')
    pdf.cell(95, 6, 'Firma Vendedor', 0, 0, 'C')
    pdf.cell(95, 6, 'Firma Cliente', 0, 1, 'C')

    pdf_output = pdf.output()
    return bytes(pdf_output) if not isinstance(pdf_output, bytes) else pdf_output

def _norm_txt(s):
    import unicodedata, re
    if not s:
        return ""
    s = str(s).lower().replace("&", " y ").replace("ō", "o").replace("ô", "o").replace("ü", "u")
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return " ".join(s.split())

def _buscar_receta_por_texto(fragmento, df_r):
    """Encuentra el producto oficial de la hoja recetas a partir de un nombre libre o abreviado de WhatsApp."""
    if df_r.empty or not fragmento:
        return None
    frag = _norm_txt(fragmento)
    # Quitar palabras de relleno habituales en chats de WhatsApp
    stop_words = {"de", "del", "la", "el", "los", "las", "un", "una", "unidades", "unidad", "unid", "un", "envases", "envase", "frascos", "frasco", "latas", "lata", "x", "por", "mandame", "preparame", "quiero", "necesito", "hola", "edu", "eduardo", "porfa", "gracias"}
    tokens_frag = [t for t in frag.split() if t not in stop_words and not t.isdigit()]
    if not tokens_frag:
        return None
    frag_clean = " ".join(tokens_frag)

    # Diccionario de alias rápidos frecuentes en WhatsApp
    alias_map = [
        ("malbec y te", "sal al malbec y te ahumado"),
        ("te ahumado", "sal al malbec y te ahumado"),
        ("lapsang", "sal al malbec y te ahumado"),
        ("poulet", "sal marina poulet roti"),
        ("tomate y puerro", "tomate y puerro"),
        ("dip ranch", "dip ranch"),
        ("ranch", "dip ranch"),
        ("vadouvan", "vadouvan"),
        ("barbacoa", "bbq"),
        ("bbq", "bbq"),
        ("limon y chile", "sal de limon y chile"),
        ("rosas y romero", "sal de rosas y romero"),
        ("hawaiana", "sal negra tipo hawaiana"),
        ("sal negra", "sal negra tipo hawaiana"),
        ("british", "sal british"),
        ("esvanetian", "sal esvanetian"),
        ("svanetian", "sal esvanetian"),
        ("desierto", "sal del desierto"),
        ("sal al malbec", "sal al malbec"),
        ("sal malbec", "sal al malbec"),
        ("ajo a las hierbas", "ajo a las hierbas gourmet"),
        ("ajo y hierbas", "ajo a las hierbas gourmet"),
        ("caldo", "caldo de autor"),
        ("colombo", "curry colombo"),
        ("nanami", "nanami togarashi"),
        ("togarashi", "nanami togarashi"),
        ("panch", "panch phoron"),
        ("pesto", "pesto siciliano con pistacho"),
        ("pistacho", "pesto siciliano con pistacho"),
        ("zaatar", "za atar"),
        ("sloppy", "sloppy joe"),
        ("sloopy", "sloppy joe"),
        ("pimienta negra", "pimienta negra de autor"),
        ("pimienta roja", "pimienta roja y pimienta larga"),
        ("pimienta verde", "pimienta verde de autor"),
        ("rooibos", "rooibos ambar africano"),
        ("karak", "te karak"),
        ("pu erh", "te pu erh rojo malbec"),
        ("puerh", "te pu erh rojo malbec"),
        ("zoco", "te verde del zoco"),
        ("espana profunda", "espana profunda"),
        ("mole", "mole mexicano de autor"),
        ("quatre", "quatre epice"),
        ("gluhwein", "gluhwein"),
        ("hot honey", "dry hot honey"),
        ("dry hot", "dry hot honey"),
    ]

    target_norm = None
    for k_alias, val_target in alias_map:
        if k_alias in frag or k_alias in frag_clean:
            target_norm = val_target
            break

    mejor_row = None
    mejor_score = 0
    for _, r in df_r.iterrows():
        nom_r = str(r.get("Nombre", ""))
        nom_norm = _norm_txt(nom_r)
        if not nom_norm:
            continue
        if target_norm and (target_norm == nom_norm or target_norm in nom_norm):
            return r
        if frag_clean == nom_norm:
            return r
        # Puntaje por coincidencia de palabras
        tokens_r = [t for t in nom_norm.split() if t not in stop_words]
        if not tokens_r:
            continue
        coincidencias = sum(1 for t in tokens_frag if t in tokens_r or any(tr.startswith(t) for tr in tokens_r if len(t) >= 3))
        if coincidencias > 0:
            score = coincidencias / max(len(tokens_r), len(tokens_frag))
            if frag_clean in nom_norm:
                score += 0.5
            if score > mejor_score and score >= 0.45:
                mejor_score = score
                mejor_row = r
    return mejor_row

def _parsear_texto_whatsapp(texto_raw, df_r):
    """
    Analiza un mensaje pegado desde WhatsApp (tanto formato B2B/Preventa con viñetas como texto libre de cliente)
    y devuelve (items_detectados, fragmentos_no_reconocidos).
    """
    import re
    if not texto_raw or not str(texto_raw).strip():
        return [], []

    lineas_Ignorar = ("nuevo pedido", "local:", "cuit:", "envio:", "envío:", "detalle del pedido", "total a abonar", "aguardamos", "vendedor:", "cliente:", "direccion:", "dirección:")
    # Separar por saltos de línea, punto y coma, o comas cuando separan ítems
    bloques = []
    for linea in str(texto_raw).splitlines():
        l_strip = linea.strip()
        if not l_strip:
            continue
        l_low = l_strip.lower()
        if any(ig in l_low for ig in lineas_Ignorar):
            continue
        # Si es una línea con formato B2B/Preventa: "▪️ 10x Sal al Malbec ($ 35,000)" o "- 5 unid. | BBQ | $ 4200"
        m_b2b = re.search(r"(?:▪️|▪|-|\*|\•)?\s*(\d+)\s*(?:x|unid\.?|unidades|un\.?)\s*\|?\s*([^($|\n]+)", l_strip, re.IGNORECASE)
        if m_b2b and ("$" in l_strip or "▪️" in l_strip or "|" in l_strip or l_strip.startswith("-")):
            bloques.append((int(m_b2b.group(1)), m_b2b.group(2).strip()))
            continue
        # Si es texto libre en una línea (ej: "Hola Edu, mandame 10 sal al malbec, 5 bbq y 8 poulet roti")
        sub_partes = re.split(r"[,;]+|\s+y\s+(?=\d)", l_strip)
        for sp in sub_partes:
            sp = sp.strip()
            if not sp:
                continue
            # Caso 1: Cantidad antes del producto (incluso con saludo delante: "mandame 10 sal al malbec", "10x bbq")
            m1 = re.search(r"(?:^|\s)(\d+)\s*(?:x|unid\.?|unidades|un\.?|envases|frascos|de)?\s+([a-zA-ZáéíóúñÁÉÍÓÚÑ].+)$", sp, re.IGNORECASE)
            if m1:
                bloques.append((int(m1.group(1)), m1.group(2).strip()))
                continue
            # Caso 2: Cantidad al final ("sal al malbec x 10", "bbq 5", "dip ranch x6")
            m2 = re.match(r"^(.+?)\s*(?:x|-|:)?\s*(\d+)\s*(?:unid\.?|unidades|un\.?|envases|frascos)?$", sp, re.IGNORECASE)
            if m2:
                bloques.append((int(m2.group(2)), m2.group(1).strip()))
                continue

    detectados = []
    no_reconocidos = []
    for cant, texto_prod in bloques:
        if cant <= 0:
            continue
        # Limpiar posibles precios residuales en el texto del producto
        texto_prod_limpio = re.sub(r"\(\s*\$.*?\)|\$.*$", "", texto_prod).strip()
        rec_row = _buscar_receta_por_texto(texto_prod_limpio, df_r)
        if rec_row is not None:
            detectados.append({
                "nombre_receta": str(rec_row["Nombre"]),
                "cantidad": int(cant),
                "receta_row": rec_row
            })
        else:
            no_reconocidos.append(f"{cant}x {texto_prod_limpio}")
    return detectados, no_reconocidos

def _armar_item_carrito_desde_producto(nombre_receta, cantidad_envases, df_lp, df_v, df_r, tipo_lista, vendedor_sel, precio_unit_override=None, precio_base_override=None):
    """Construye un diccionario item_carrito seleccionando automáticamente el lote con stock disponible."""
    nom_norm = " ".join(str(nombre_receta).lower().split())
    rec_match = df_r[df_r["Nombre"].apply(lambda x: " ".join(str(x).lower().split())) == nom_norm]
    if rec_match.empty:
        rec_row = _buscar_receta_por_texto(nombre_receta, df_r)
        if rec_row is None:
            return None, f"No se encontró la receta '{nombre_receta}'"
        nombre_oficial = str(rec_row["Nombre"])
        nom_norm = " ".join(nombre_oficial.lower().split())
    else:
        rec_row = rec_match.iloc[0]
        nombre_oficial = str(rec_row["Nombre"])

    # Buscar lotes de este producto por Id_Receta o nombre normalizado (evita desfasajes como espacios dobles)
    rid_rec = str(int(_parse_float(rec_row.get("Id", 0)))) if _parse_float(rec_row.get("Id", 0)) > 0 else ""
    df_lotes_disp = calcular_lotes_terminados_disponibles(df_lp, df_v, df_r, incluir_archivados=True)
    if df_lotes_disp.empty:
        return None, f"No hay ningún lote cargado para '{nombre_oficial}'"

    lotes_prod = pd.DataFrame()
    if rid_rec:
        lotes_prod = df_lotes_disp[df_lotes_disp["Id_Receta"].astype(str) == rid_rec].copy()
    if lotes_prod.empty:
        lotes_prod = df_lotes_disp[df_lotes_disp["Producto"].apply(normalizar_nombre_clave) == normalizar_nombre_clave(nombre_oficial)].copy()
    if lotes_prod.empty:
        return None, f"No hay ningún lote cargado para '{nombre_oficial}'"

    # Elegir el lote con mayor stock disponible (FIFO si empatan, sino el primero con saldo positivo)
    lotes_con_saldo = lotes_prod[lotes_prod["KG_Disponibles"] > 0.0005].copy()
    if not lotes_con_saldo.empty:
        lotes_con_saldo["_f_dt"] = pd.to_datetime(lotes_con_saldo["Fecha_Produccion"], errors="coerce")
        mejor_lote_row = lotes_con_saldo.sort_values(["_f_dt", "Lote_Produccion"]).iloc[0]
    else:
        mejor_lote_row = lotes_prod.sort_values("KG_Disponibles", ascending=False).iloc[0]

    mejor_stock = _parse_float(mejor_lote_row.get("KG_Disponibles", 0))
    lote_sel = str(mejor_lote_row["Lote_Produccion"])
    costo_unitario_lote = _parse_float(mejor_lote_row.get("Costo_Unitario_KG", 0))
    gramaje_envase = _parse_float(mejor_lote_row.get("Gramaje_Por_Envase", 0))
    if gramaje_envase <= 0:
        gramaje_envase = _parse_float(rec_row.get("Gramaje_Venta", rec_row.get("Base_g", 50.0)), 50.0)
        if gramaje_envase <= 0:
            gramaje_envase = 50.0

    p_min = _parse_float(rec_row.get("Precio_Venta", 0))
    p_may = _parse_float(rec_row.get("Precio_Mayorista", 0))
    p_pvp_sug = _parse_float(rec_row.get("PVP_Sugerido", 0))
    if p_pvp_sug <= 0:
        p_pvp_sug = p_min

    p_base_unit = p_min if tipo_lista == "Minorista" else p_may
    if precio_base_override is not None and precio_base_override > 0:
        p_base_unit = float(precio_base_override)
    elif precio_unit_override is not None and precio_unit_override > 0 and vendedor_sel == "Rojo Malbec (Directo)":
        p_base_unit = float(precio_unit_override)

    p_cli_unit = float(precio_unit_override) if (precio_unit_override is not None and precio_unit_override > 0) else p_base_unit

    v_env = int(max(cantidad_envases, 1))
    v_cant_kg = (v_env * gramaje_envase) / 1000.0
    v_p_kg_final = (p_base_unit * 1000.0 / gramaje_envase) if gramaje_envase > 0 else 0.0
    subtotal_rm = v_cant_kg * v_p_kg_final
    facturado_cli = p_cli_unit * v_env
    comision_vend = max(0.0, facturado_cli - subtotal_rm) if vendedor_sel != "Rojo Malbec (Directo)" else 0.0

    item_carrito = {
        "Producto": nombre_oficial,
        "Lote": lote_sel,
        "Descripción": f"{v_env} envases de {gramaje_envase:g}g",
        "Unidades": v_env,
        "Cant_KG": float(v_cant_kg),
        "Precio_Unit": float(p_cli_unit),
        "PVP_Sugerido": float(p_pvp_sug),
        "Precio_KG": float(v_p_kg_final),
        "Subtotal": float(subtotal_rm),
        "Costo_KG": float(costo_unitario_lote),
        "Vendedor": vendedor_sel,
        "Precio_Facturado_Cliente": float(facturado_cli),
        "Comision_Vendedor": float(comision_vend),
        "Estado_Comision": "Pagada" if vendedor_sel == "Rojo Malbec (Directo)" else "Pendiente"
    }
    aviso_stock = None
    if v_cant_kg > mejor_stock:
        aviso_stock = f"⚠️ '{nombre_oficial}' ({v_env} un. = {v_cant_kg:.3f} kg) supera el stock del lote {lote_sel} ({mejor_stock:.3f} kg disp.)."
    return item_carrito, aviso_stock

def _detectar_familia_venta(nombre_producto):
    """Clasifica el producto reutilizando la regla común en 1º Sales, 2º Blends, 3º Pimientas, 4º Tés."""
    fam_ord, _, fam_emoji = clasificar_familia_producto(nombre_producto)
    return fam_ord, fam_emoji


def _enriquecer_dataframe_ventas(df_v, df_lp, df_r):
    """
    Cruza `ventas` contra `lotes_produccion` y `recetas` usando Id_Receta y nombres
    normalizados, calcula envases exactos y clasifica Canal y Tipo_Movimiento
    (Venta Comercial vs Regalo/Degustación vs Descarte/Merma).
    """
    df_out = df_v.copy()
    for col, default_val in (
        ("Precio_Facturado_Cliente", None),
        ("Comision_Vendedor", 0.0),
        ("Vendedor", "Rojo Malbec (Directo)"),
        ("Remito_ID", ""),
        ("Forma_Pago", ""),
    ):
        if col not in df_out.columns:
            df_out[col] = df_out["Precio_Total"] if default_val is None else default_val

    por_id, por_nom = construir_indice_recetas(df_r)
    lote_info = {}
    if df_lp is not None and not df_lp.empty:
        for _, rlp in df_lp.iterrows():
            l_cod = str(rlp.get("Lote_Produccion", "")).strip()
            if not l_cod:
                continue
            rid_num = int(_parse_float(rlp.get("Id_Receta", 0)))
            rid_str = str(rid_num) if rid_num > 0 else str(rlp.get("Id_Receta", "")).strip()
            p_raw = str(rlp.get("Producto", "")).strip()
            rec_row = por_id.get(rid_str)
            if rec_row is None:
                rec_row = por_nom.get(normalizar_nombre_clave(p_raw))
            p_oficial = str(rec_row.get("Nombre", "")).strip() if rec_row is not None else p_raw
            gram = _parse_float(rlp.get("Gramaje_Por_Envase", 0))
            if gram <= 0 and rec_row is not None:
                gram = _parse_float(rec_row.get("Gramaje_Venta", 0))
            lote_info[l_cod] = (p_oficial or p_raw, gram)

    prods, fams, gramajes, envases_lst, tipos_mov, canales = [], [], [], [], [], []
    for _, rv in df_out.iterrows():
        lote_cod = str(rv.get("Lote_Produccion", "")).strip()
        p_nom = ""
        gram = 0.0
        if lote_cod in lote_info:
            p_nom, gram = lote_info[lote_cod]
        elif lote_cod.startswith("SIN-LOTE:"):
            raw_sin = lote_cod[len("SIN-LOTE:"):].strip()
            rec_row = por_nom.get(normalizar_nombre_clave(raw_sin))
            p_nom = str(rec_row.get("Nombre", "")).strip() if rec_row is not None else raw_sin
            gram = _parse_float(rec_row.get("Gramaje_Venta", 0)) if rec_row is not None else 100.0
        else:
            p_nom = str(rv.get("Producto", "")).strip() or "Producto sin identificar"
            rec_row = por_nom.get(normalizar_nombre_clave(p_nom))
            gram = _parse_float(rec_row.get("Gramaje_Venta", 0)) if rec_row is not None else 100.0

        if gram <= 0:
            gram = 100.0
        kg_v = _parse_float(rv.get("Cantidad_Vendida_KG", 0))
        env = int(round((kg_v * 1000.0) / gram)) if (kg_v > 0 and gram > 0) else 0
        if env <= 0 and kg_v > 0:
            env = 1

        vend = str(rv.get("Vendedor", "Rojo Malbec (Directo)")).strip()
        pago = str(rv.get("Forma_Pago", "")).strip()
        rem_id = str(rv.get("Remito_ID", "")).strip()

        if pago == "Sin Cargo" or vend == "Ajuste Stock (Regalo)" or rem_id.startswith("REG-"):
            t_mov = "🎁 Regalo / Degustación"
            canal = "🎁 Regalo / Degustación"
        elif pago == "Merma" or vend == "Ajuste Stock (Descarte)" or rem_id.startswith("MER-"):
            t_mov = "🗑️ Descarte / Merma"
            canal = "🗑️ Descarte / Merma"
        else:
            t_mov = "🛒 Venta Comercial"
            if vend == "Feria" or rem_id.startswith("FER-"):
                canal = "🎪 Feria"
            elif rem_id.startswith("MOST-"):
                canal = "🏠 Mostrador"
            elif rem_id.startswith("B2B-"):
                canal = "📦 Mayorista B2B"
            elif vend not in ("Rojo Malbec (Directo)", "", "Feria", "B2B POS"):
                canal = "🤝 Preventa"
            else:
                canal = "💼 Venta Directa / Remito"

        _, _, fam_emoji = clasificar_familia_producto(p_nom)
        prods.append(p_nom)
        fams.append(fam_emoji)
        gramajes.append(gram)
        envases_lst.append(env)
        tipos_mov.append(t_mov)
        canales.append(canal)

    df_out["Producto"] = prods
    df_out["Familia"] = fams
    df_out["Gramaje_Ref"] = gramajes
    df_out["Envases"] = envases_lst
    df_out["Tipo_Movimiento"] = tipos_mov
    df_out["Canal"] = canales
    df_out["Fecha_dt"] = pd.to_datetime(df_out["Fecha_Venta"], errors="coerce")
    return df_out


def _render_ranking_productos_vendidos(df_comercial, df_regalos, df_mermas):
    """Muestra el Ranking de Productos Más Vendidos sobre ventas reales (sin regalos/mermas)."""
    st.markdown("#### 🏆 Ranking de Productos Más Vendidos")
    if df_comercial.empty:
        st.info("Todavía no hay ventas comerciales registradas para armar el ranking.")
        return

    c_per, c_can, c_ord = st.columns([1.4, 1.4, 1.4])
    periodo = c_per.selectbox(
        "Período",
        ["Histórico completo", "Últimos 30 días", "Últimos 90 días", "Año actual", "Rango personalizado"],
        key="rank_periodo",
    )
    canales_disp = ["Todos los canales"] + sorted(df_comercial["Canal"].dropna().unique().tolist())
    canal_sel = c_can.selectbox("Canal de Venta", canales_disp, key="rank_canal")
    criterio = c_ord.selectbox(
        "Ordenar por",
        ["📦 Envases Vendidos", "💵 Facturación ($)", "📈 Ganancia Neta ($)"],
        key="rank_orden",
    )

    df_f = df_comercial.copy()
    hoy = pd.Timestamp.now().normalize()
    if periodo == "Últimos 30 días":
        df_f = df_f[df_f["Fecha_dt"] >= (hoy - pd.Timedelta(days=30))]
    elif periodo == "Últimos 90 días":
        df_f = df_f[df_f["Fecha_dt"] >= (hoy - pd.Timedelta(days=90))]
    elif periodo == "Año actual":
        df_f = df_f[df_f["Fecha_dt"].dt.year == hoy.year]
    elif periodo == "Rango personalizado":
        f1, f2 = st.columns(2)
        min_d = df_f["Fecha_dt"].min()
        def_ini = min_d.date() if pd.notna(min_d) else (hoy - pd.Timedelta(days=30)).date()
        d_ini = f1.date_input("Desde", value=def_ini, key="rank_desde")
        d_fin = f2.date_input("Hasta", value=hoy.date(), key="rank_hasta")
        df_f = df_f[(df_f["Fecha_dt"].dt.date >= d_ini) & (df_f["Fecha_dt"].dt.date <= d_fin)]

    if canal_sel != "Todos los canales":
        df_f = df_f[df_f["Canal"] == canal_sel]

    if df_f.empty:
        st.info("No hay ventas para el filtro elegido.")
        return

    rank = (
        df_f.groupby(["Familia", "Producto"], as_index=False)
        .agg(
            Envases=("Envases", "sum"),
            KG=("Cantidad_Vendida_KG", "sum"),
            Facturacion=("Precio_Total", "sum"),
            Ganancia_Neta=("Ganancia_Neta", "sum"),
        )
    )
    tot_env = max(1, int(rank["Envases"].sum()))
    rank["Pct_Unidades"] = (rank["Envases"] / tot_env) * 100.0

    col_map = {
        "📦 Envases Vendidos": "Envases",
        "💵 Facturación ($)": "Facturacion",
        "📈 Ganancia Neta ($)": "Ganancia_Neta",
    }
    sort_col = col_map[criterio]
    rank = rank.sort_values([sort_col, "Facturacion"], ascending=[False, False]).reset_index(drop=True)
    rank.insert(0, "#", range(1, len(rank) + 1))

    c_tab, c_graf = st.columns([1.45, 1])
    with c_tab:
        st.dataframe(
            rank[["#", "Familia", "Producto", "Envases", "KG", "Facturacion", "Ganancia_Neta", "Pct_Unidades"]],
            use_container_width=True,
            hide_index=True,
            height=360,
            column_config={
                "#": st.column_config.NumberColumn("#", format="%d"),
                "Envases": st.column_config.NumberColumn("Envases", format="%d env"),
                "KG": st.column_config.NumberColumn("KG", format="%.2f kg"),
                "Facturacion": st.column_config.NumberColumn("Facturación ($)", format="$ %,.0f"),
                "Ganancia_Neta": st.column_config.NumberColumn("Ganancia Neta", format="$ %,.0f"),
                "Pct_Unidades": st.column_config.NumberColumn("% Un.", format="%.1f%%"),
            },
        )
    with c_graf:
        st.caption(f"Top 10 por {criterio}")
        top10 = rank.head(10).set_index("Producto")[[sort_col]]
        st.bar_chart(top10)

    if not df_regalos.empty or not df_mermas.empty:
        with st.expander("🎁 / 🗑️ Ver detalle de Regalos, Degustaciones y Descartes", expanded=False):
            df_otros = pd.concat([df_regalos, df_mermas], ignore_index=True)
            df_otros["Costo_Ref"] = df_otros["Ganancia_Neta"].abs()
            res_otros = (
                df_otros.groupby(["Tipo_Movimiento", "Familia", "Producto"], as_index=False)
                .agg(Envases=("Envases", "sum"), KG=("Cantidad_Vendida_KG", "sum"), Costo_Ref=("Costo_Ref", "sum"))
                .sort_values(["Tipo_Movimiento", "Envases"], ascending=[True, False])
            )
            st.dataframe(
                res_otros,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Tipo_Movimiento": "Motivo",
                    "Envases": st.column_config.NumberColumn("Envases", format="%d env"),
                    "KG": st.column_config.NumberColumn("KG", format="%.3f kg"),
                    "Costo_Ref": st.column_config.NumberColumn("Costo Prod. ($)", format="$ %,.0f"),
                },
            )

def render_ventas_tab():
    st.subheader("💰 Módulo de Ventas, Ganancias y Costo por Kilo")
    
    df_v = get_df("ventas")
    df_lp = get_df("lotes_produccion")
    df_r = get_df("recetas")
    df_c = get_df("clientes")
    
    
    tab_stock_inicial, tab_venta, tab_ganancia = st.tabs(["📝 Stock Inicial de Lotes", "💰 Registrar Venta", "📈 Reporte de Ganancias"])
    
    # 5.1. Módulo de Stock Inicial de Lotes
    with tab_stock_inicial:
        # ... (Código de stock inicial sin cambios significativos, solo asegurar que use df_c si fuera necesario, pero no lo es aquí)
        st.markdown("### 📝 Registro de Stock Inicial de Producto Terminado (Pre-ERP)")
        st.warning("¡ADVERTENCIA! Use esta sección SOLO para cargar stock antiguo. NO descontará materia prima ni registrará trazabilidad.")
        
        productos_opts = sorted(df_r["Nombre"].unique()) if not df_r.empty else []

        if not productos_opts:
            st.info("Debe crear recetas en la Pestaña 2 primero.")
        else:
            st.info("Utilice esta sección para cargar stock que ya tiene en estantería (anterior al sistema).")
            
            p_sel = st.selectbox("1. Seleccionar Producto", productos_opts, help="Elija el producto del cual desea cargar stock inicial.")
            match_r = df_r[df_r["Nombre"] == p_sel]
            if match_r.empty:
                st.warning("No se encontró el producto seleccionado.")
                return
            r_data = match_r.iloc[0]
            codigo_receta = r_data["Codigo"] if pd.notna(r_data.get("Codigo")) else "SINC"
            lote_sugerido = f"{codigo_receta}-{datetime.now().strftime('%y%m%d')}"

            st.markdown("---")
            st.markdown("#### 📝 Datos del Lote")
            
            col_p1, col_p2 = st.columns(2)
            p_cant_kg = col_p1.number_input("Cantidad Producida Total (KG)", min_value=0.0, step=0.1)
            p_costo_unitario = col_p2.number_input("Costo Unitario REAL por KG ($)", min_value=0.0, step=100.0)
            
            col_l1, col_l2 = st.columns(2)
            p_lote = col_l1.text_input("Código de Lote", value=lote_sugerido)
            
            st.markdown("#### 📦 Información de Envases (Fraccionamiento)")
            col_e1, col_e2 = st.columns(2)
            p_cantidad_envases = col_e1.number_input("Cantidad de Envases (Unidades)", min_value=0, value=0, step=1)
            p_gramaje = col_e2.number_input("Contenido por Envase (gramos)", min_value=0.0, value=0.0, step=10.0)
            
            if p_cantidad_envases > 0 and p_gramaje > 0:
                calc_kg = (p_cantidad_envases * p_gramaje) / 1000
                if abs(calc_kg - p_cant_kg) > 0.01:
                    st.warning(f"⚠️ Atención: El peso total ({p_cant_kg} kg) no coincide con los envases ({p_cantidad_envases} x {p_gramaje}g = {calc_kg} kg).")

            st.markdown("---")
            if st.button("🚀 REGISTRAR STOCK INICIAL", type="primary", use_container_width=True):
                if p_cant_kg > 0 and p_costo_unitario > 0:
                    rid = r_data["Id"]
                    lote_produccion = p_lote if p_lote else lote_sugerido
                    costo_total = p_cant_kg * p_costo_unitario
                    nuevo_lote = {
                        "Lote_Produccion": lote_produccion,
                        "Id_Receta": rid,
                        "Producto": p_sel,
                        "Kilos_Producidos": float(p_cant_kg),
                        "Cantidad_Envases": float(p_cantidad_envases),
                        "Gramaje_Por_Envase": float(p_gramaje),
                        "Costo_Total_MateriaPrima": float(costo_total), 
                        "Costo_Unitario_KG": float(p_costo_unitario),
                        "Fecha_Produccion": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    }
                    # FIX BUG #7: Leer datos frescos de Google Sheets
                    df_lp_current = load_data("lotes_produccion")
                    save_data("lotes_produccion", pd.concat([df_lp_current, pd.DataFrame([nuevo_lote])], ignore_index=True))
                    # Forzar recarga del session_state
                    st.session_state["lotes_produccion"] = load_data("lotes_produccion")
                    st.success(f"✅ ¡Éxito! Se cargaron **{p_cant_kg} kg** de **{p_sel}** (Lote: {lote_produccion})")
                    st.rerun()

    # 5.2. Registrar Venta
    with tab_venta:
        st.markdown("### 🏪 Registro de Ventas")
        
        if df_c.empty:
            st.warning("⚠️ Debe registrar al menos un Cliente en la Pestaña 3 antes de vender.")
        elif df_lp.empty:
            st.warning("⚠️ No hay lotes de producción disponibles.")
        else:
            # Cargar vendedores desde DB
            df_vend = load_data("vendedores")
            if not df_vend.empty:
                vendedores_activos = df_vend[df_vend["Activo"].astype(str).str.upper().isin(["TRUE", "1", "YES"])]["Nombre"].tolist()
            else:
                vendedores_activos = []
            vendedores_list = ["Rojo Malbec (Directo)"] + sorted(vendedores_activos)
            clientes_list = sorted(df_c["Nombre"].unique())
            formas_pago_list = ["Efectivo", "Transferencia", "Cheque", "Cuenta Corriente", "Otro"]

            # --- RECUPERACIÓN AUTOMÁTICA DE BORRADOR ANTE CORTE DE LUZ O CIERRE ---
            borradores_data = _load_borradores()
            if "carrito" not in st.session_state:
                activo_saved = borradores_data.get("activo", {})
                items_saved = activo_saved.get("items", [])
                if items_saved:
                    st.session_state["carrito"] = items_saved
                    if activo_saved.get("vendedor") in vendedores_list:
                        st.session_state["venta_vendedor_sel"] = activo_saved.get("vendedor")
                    if activo_saved.get("cliente") in clientes_list:
                        st.session_state["venta_cliente_sel"] = activo_saved.get("cliente")
                    if activo_saved.get("forma_pago") in formas_pago_list:
                        st.session_state["venta_forma_pago_sel"] = activo_saved.get("forma_pago")
                    if activo_saved.get("tipo_lista") in ["Minorista", "Mayorista"]:
                        st.session_state["tipo_lista_v6"] = activo_saved.get("tipo_lista")
                    st.session_state["_aviso_borrador_recuperado"] = activo_saved.get("updated_at", "")
                else:
                    st.session_state["carrito"] = []

            # --- BANNER DE DESCARGA INMEDIATA DEL ÚLTIMO REMITO CONFIRMADO ---
            if st.session_state.get("ultimo_remito_pdf"):
                ult = st.session_state["ultimo_remito_pdf"]
                st.success(f"✅ Venta confirmada: **{ult['id']}** — Cliente: **{ult['cliente']}** — Cantidad Total: **{ult['unidades']} un.** — Total: **$ {ult['total']:,.2f}**")
                c_dl1, c_dl2 = st.columns([3, 1])
                if ult.get("bytes"):
                    c_dl1.download_button(
                        f"⬇️ Descargar Remito PDF ({ult['id']})",
                        data=ult["bytes"],
                        file_name=f"{ult['id']}.pdf",
                        mime="application/pdf",
                        type="primary",
                        use_container_width=True,
                        key=f"dl_fast_{ult['id']}"
                    )
                if c_dl2.button("✖️ Cerrar aviso", key="close_ult_rem", use_container_width=True):
                    del st.session_state["ultimo_remito_pdf"]
                    st.rerun()
                st.divider()

            # --- AVISO SI SE RECUPERÓ UN PEDIDO TRAS CORTE DE LUZ / CIERRE ---
            if st.session_state.get("_aviso_borrador_recuperado") and st.session_state.get("carrito"):
                st.info(f"🔄 **Pedido en curso recuperado automáticamente** ({len(st.session_state['carrito'])} producto/s cargados — última modificación: {st.session_state['_aviso_borrador_recuperado']}).")

            # --- PANEL DE PEDIDOS EN ESPERA ---
            pedidos_espera = borradores_data.get("en_espera", [])
            if pedidos_espera:
                with st.expander(f"⏸️ Pedidos en Espera ({len(pedidos_espera)}) — Clic para ver o retomar", expanded=False):
                    for idx_esp, ped in enumerate(pedidos_espera):
                        items_ped = ped.get("items", [])
                        tot_ped = sum(_parse_float(x.get("Precio_Facturado_Cliente", x.get("Subtotal", 0))) for x in items_ped)
                        c_e1, c_e2, c_e3 = st.columns([3, 1, 1])
                        c_e1.markdown(f"**{ped.get('cliente', 'Sin cliente')}** ({ped.get('tipo_lista', 'Minorista')}) — {len(items_ped)} ítem(s) — **${tot_ped:,.2f}** *(guardado {ped.get('fecha', '')})*")
                        if c_e2.button("▶️ Retomar", key=f"retomar_esp_{idx_esp}", use_container_width=True, type="primary"):
                            # Si hay un carrito activo ahora mismo, lo pasamos a espera para no perderlo
                            carrito_actual = st.session_state.get("carrito", [])
                            ped_a_retomar = pedidos_espera.pop(idx_esp)
                            if carrito_actual:
                                pedidos_espera.append({
                                    "id": f"ESP-{datetime.now().strftime('%H%M%S')}",
                                    "cliente": st.session_state.get("venta_cliente_sel", clientes_list[0]),
                                    "vendedor": st.session_state.get("venta_vendedor_sel", vendedores_list[0]),
                                    "forma_pago": st.session_state.get("venta_forma_pago_sel", formas_pago_list[0]),
                                    "tipo_lista": st.session_state.get("tipo_lista_v6", "Minorista"),
                                    "items": carrito_actual,
                                    "fecha": datetime.now().strftime("%d/%m %H:%M")
                                })
                            st.session_state["carrito"] = ped_a_retomar.get("items", [])
                            if ped_a_retomar.get("vendedor") in vendedores_list:
                                st.session_state["venta_vendedor_sel"] = ped_a_retomar.get("vendedor")
                            if ped_a_retomar.get("cliente") in clientes_list:
                                st.session_state["venta_cliente_sel"] = ped_a_retomar.get("cliente")
                            if ped_a_retomar.get("forma_pago") in formas_pago_list:
                                st.session_state["venta_forma_pago_sel"] = ped_a_retomar.get("forma_pago")
                            if ped_a_retomar.get("tipo_lista") in ["Minorista", "Mayorista"]:
                                st.session_state["tipo_lista_v6"] = ped_a_retomar.get("tipo_lista")
                            borradores_data["en_espera"] = pedidos_espera
                            borradores_data["activo"] = {
                                "items": st.session_state["carrito"],
                                "cliente": st.session_state.get("venta_cliente_sel", clientes_list[0]),
                                "vendedor": st.session_state.get("venta_vendedor_sel", vendedores_list[0]),
                                "forma_pago": st.session_state.get("venta_forma_pago_sel", formas_pago_list[0]),
                                "tipo_lista": st.session_state.get("tipo_lista_v6", "Minorista"),
                                "updated_at": datetime.now().strftime("%d/%m/%Y %H:%M:%S")
                            }
                            _save_borradores(borradores_data)
                            st.toast("✅ Pedido retomado")
                            st.rerun()
                        if c_e3.button("🗑️ Descartar", key=f"del_esp_{idx_esp}", use_container_width=True):
                            pedidos_espera.pop(idx_esp)
                            borradores_data["en_espera"] = pedidos_espera
                            _save_borradores(borradores_data)
                            st.rerun()

            # --- PANEL DE CLIENTE, VENDEDOR Y PAGO (PERSISTENTE) ---
            st.markdown("#### 1. Identificación Comercial")
            col_c1, col_c2, col_c3 = st.columns(3)
            
            vendedor_sel = col_c1.selectbox("Vendedor / Canal", vendedores_list, key="venta_vendedor_sel")
            cliente_sel = col_c2.selectbox("Seleccionar Cliente", clientes_list, key="venta_cliente_sel")
            forma_pago = col_c3.selectbox("Forma de Pago", formas_pago_list, key="venta_forma_pago_sel")

            # --- PANEL: IMPORTAR PEDIDO DE WHATSAPP / B2B / PREVENTA ---
            try:
                df_ped_b2b = load_data("Pedidos_B2B")
                pendientes_b2b = df_ped_b2b[df_ped_b2b["Estado"].astype(str).str.strip() == "Pendiente"] if not df_ped_b2b.empty and "Estado" in df_ped_b2b.columns else pd.DataFrame()
            except Exception:
                df_ped_b2b = pd.DataFrame()
                pendientes_b2b = pd.DataFrame()

            cant_pend_b2b = len(pendientes_b2b)
            titulo_wa = f"📲 Importar Pedido de WhatsApp (3544308380) / B2B" + (f" — 🔴 {cant_pend_b2b} pendiente(s)" if cant_pend_b2b > 0 else "")
            with st.expander(titulo_wa, expanded=(cant_pend_b2b > 0)):
                tab_wa_texto, tab_wa_b2b = st.tabs([
                    "💬 Pegar Mensaje de WhatsApp (Lector Inteligente)",
                    f"📥 Pedidos desde Web B2B / Preventa ({cant_pend_b2b})"
                ])

                with tab_wa_texto:
                    st.caption("Copiá el mensaje que te mandó el cliente por WhatsApp (escrito a mano o del catálogo) y pegalo acá. El sistema detecta cantidades, productos y lotes automáticamente.")
                    col_wt1, col_wt2 = st.columns([3, 1])
                    texto_wa_input = col_wt1.text_area(
                        "Mensaje de WhatsApp",
                        placeholder="Ejemplo:\n10 Sal al Malbec\n5 BBQ\n6 Dip Ranch\n8 Poulet Roti",
                        height=110,
                        key="wa_raw_text_input"
                    )
                    lista_wa_sel = col_wt2.radio("Lista a aplicar", ["Mayorista", "Minorista"], index=0, key="wa_lista_sel")
                    reemplazar_cart = col_wt2.checkbox("Limpiar carrito actual antes de cargar", value=False, key="wa_clear_before")

                    if st.button("🛒 RECONOCER Y CARGAR AL CARRITO", type="primary", use_container_width=True, key="btn_parse_wa"):
                        detectados, no_reconocidos = _parsear_texto_whatsapp(texto_wa_input, df_r)
                        if not detectados:
                            st.error("No se detectaron productos con cantidad. Escribí por ejemplo: '10 Sal al Malbec, 5 BBQ'.")
                        else:
                            if reemplazar_cart:
                                st.session_state["carrito"] = []
                            st.session_state["tipo_lista_v6"] = lista_wa_sel
                            agregados_ok = 0
                            avisos_lote = []
                            for d_it in detectados:
                                item_c, aviso = _armar_item_carrito_desde_producto(
                                    d_it["nombre_receta"], d_it["cantidad"],
                                    df_lp, df_v, df_r, lista_wa_sel, vendedor_sel
                                )
                                if item_c is not None:
                                    st.session_state["carrito"].append(item_c)
                                    agregados_ok += 1
                                if aviso:
                                    avisos_lote.append(aviso)
                            _guardar_carrito_activo(st.session_state["carrito"], cliente_sel, vendedor_sel, forma_pago, lista_wa_sel)
                            st.session_state["_wa_feedback"] = {
                                "ok": f"✅ Se cargaron **{agregados_ok} producto(s)** al carrito ({lista_wa_sel}).",
                                "no_rec": no_reconocidos,
                                "avisos": avisos_lote
                            }
                            st.rerun()

                    if st.session_state.get("_wa_feedback"):
                        fb = st.session_state.pop("_wa_feedback")
                        st.success(fb["ok"])
                        if fb.get("no_rec"):
                            st.warning("⚠️ No se reconocieron estos fragmentos: " + ", ".join(fb["no_rec"]))
                        for av in fb.get("avisos", []):
                            st.warning(av)

                with tab_wa_b2b:
                    if pendientes_b2b.empty:
                        st.info("No hay pedidos pendientes enviados desde los portales B2B o Preventa en este momento.")
                    else:
                        for idx_b2b, row_b2b in pendientes_b2b.iterrows():
                            ped_id_b2b = str(row_b2b.get("Pedido_ID", ""))
                            cli_b2b = str(row_b2b.get("Cliente", ""))
                            fec_b2b = str(row_b2b.get("Fecha", ""))
                            tot_b2b = str(row_b2b.get("Total", "0"))
                            st.markdown(f"**📦 {ped_id_b2b}** — **{cli_b2b}** — 📅 {fec_b2b} — 💰 **${tot_b2b}**")
                            try:
                                items_b2b = json.loads(row_b2b.get("Items_JSON", "[]"))
                            except Exception:
                                items_b2b = []
                            if items_b2b:
                                resumen_it = " · ".join(f"**{it.get('cantidad', 1)}x** {it.get('nombre', '')}" for it in items_b2b)
                                st.caption(resumen_it)
                            cb1, cb2 = st.columns([2, 1])
                            if cb1.button(f"🛒 Cargar pedido {ped_id_b2b} al Carrito", key=f"load_b2b_cart_{idx_b2b}", type="primary", use_container_width=True):
                                st.session_state["carrito"] = []
                                st.session_state["tipo_lista_v6"] = "Mayorista"
                                for it in items_b2b:
                                    p_unit_ov = _parse_float(it.get("precioFinal", 0))
                                    p_base_ov = _parse_float(it.get("precioBase", 0))
                                    vend_it = it.get("vendedor", vendedor_sel)
                                    if vend_it not in vendedores_list:
                                        vend_it = vendedor_sel
                                    item_c, _ = _armar_item_carrito_desde_producto(
                                        it.get("nombre", ""), int(it.get("cantidad", 1)),
                                        df_lp, df_v, df_r, "Mayorista", vend_it,
                                        precio_unit_override=(p_unit_ov if p_unit_ov > 0 else None),
                                        precio_base_override=(p_base_ov if p_base_ov > 0 else None)
                                    )
                                    if item_c is not None:
                                        st.session_state["carrito"].append(item_c)
                                df_ped_b2b.at[idx_b2b, "Estado"] = "En Carrito"
                                save_data("Pedidos_B2B", df_ped_b2b)
                                _guardar_carrito_activo(st.session_state["carrito"], cliente_sel, vendedor_sel, forma_pago, "Mayorista")
                                st.toast(f"✅ Pedido {ped_id_b2b} cargado al carrito")
                                st.rerun()
                            if cb2.button("🗑️ Descartar", key=f"disc_b2b_{idx_b2b}", use_container_width=True):
                                df_ped_b2b.at[idx_b2b, "Estado"] = "Cancelado"
                                save_data("Pedidos_B2B", df_ped_b2b)
                                st.rerun()
                            st.markdown("---")
            
            st.divider()
            
            # --- SELECCIÓN DE PRODUCTO/LOTE (ERGONÓMICO: FAMILIA -> PRODUCTO -> ENVASES -> LOTE) ---
            st.markdown("#### 2. Selección de Productos")
            col_f1, col_f2 = st.columns([3.2, 1])
            familias_opciones = ["🏠 Todos", "🧂 Sales", "🌿 Blends", "🌶️ Pimientas", "🍵 Tés"]
            familia_sel = col_f1.radio("Filtrar por Familia", familias_opciones, horizontal=True, key="venta_familia_filtro")
            solo_con_stock = col_f2.checkbox("Solo lotes con stock", value=True, key="venta_solo_stock_chk")

            # Construir etiquetas descriptivas ordenadas por: 1º Sales, 2º Blends, 3º Pimientas, 4º Tés -> Producto (A-Z)
            df_lotes_disp = calcular_lotes_terminados_disponibles(df_lp, df_v, df_r, incluir_archivados=False)
            lote_display_map = {}
            lotes_meta = []

            for solo_disp_flag in ([True, False] if solo_con_stock else [False]):
                lote_display_map.clear()
                lotes_meta.clear()
                for _, row_lp in df_lotes_disp.iterrows():
                    _lote = str(row_lp["Lote_Produccion"])
                    _prod = str(row_lp["Producto"])
                    _fecha = str(row_lp.get("Fecha_Produccion", ""))[:10]
                    _stock = float(row_lp.get("KG_Disponibles", 0.0))
                    _gramaje = float(row_lp.get("Gramaje_Por_Envase", 0.0))
                    _env_disp = int(row_lp.get("Envases_Disponibles", 0))
                    _fam_ord, _fam_nom = _detectar_familia_venta(_prod)

                    if familia_sel != "🏠 Todos" and _fam_nom != familia_sel:
                        continue
                    if solo_disp_flag and _stock <= 0.0005 and _env_disp <= 0:
                        continue

                    _env_txt = f"{_env_disp} env." if _gramaje > 0 else f"{_stock:.2f} kg"
                    lote_display_map[_lote] = f"{_prod}  ▸  {_env_txt} ({_stock:.3f} kg)  ▸  [{_fam_nom}]  ▸  Lote: {_lote} ({_fecha})"
                    lotes_meta.append((_fam_ord, _prod.lower(), -_stock, _lote))
                if lotes_meta:
                    break

            lotes_meta.sort(key=lambda x: (x[0], x[1], x[2], x[3]))
            lotes_opts = [x[3] for x in lotes_meta]
            if not lotes_opts:
                st.warning("No hay lotes para la familia seleccionada.")
                return
            lote_sel = st.selectbox("Seleccionar Producto y Lote a Vender (Escribí el nombre para buscar rápido)", lotes_opts, format_func=lambda x: lote_display_map.get(x, x))
            
            lote_match = df_lp[df_lp["Lote_Produccion"] == lote_sel]
            if lote_match.empty:
                st.warning("No se encontró información del lote seleccionado.")
                return
            lote_data = lote_match.iloc[0]
            producto_lote = lote_data['Producto']
            costo_unitario_lote = lote_data['Costo_Unitario_KG']
            kg_producidos = lote_data['Kilos_Producidos']
            cantidad_envases_lote = float(lote_data.get('Cantidad_Envases', 0))
            gramaje_envase = float(lote_data.get('Gramaje_Por_Envase', 0))
            
            # Stock disponible
            kg_vendidos = df_v[df_v['Lote_Produccion'] == lote_sel]['Cantidad_Vendida_KG'].sum() if not df_v.empty else 0
            stock_disponible_kg = kg_producidos - kg_vendidos
            
            # Obtener código del producto desde la receta
            _rid_info = lote_data.get("Id_Receta")
            _receta_panel = df_r[df_r["Id"] == _rid_info]
            if _receta_panel.empty:
                _receta_panel = df_r[df_r["Nombre"].apply(lambda x: " ".join(str(x).lower().split())) == " ".join(str(producto_lote).lower().split())]
            codigo_producto = "—"
            if not _receta_panel.empty:
                _cod_val = _receta_panel.iloc[0].get("Codigo")
                codigo_producto = str(_cod_val) if pd.notna(_cod_val) and str(_cod_val).strip().lower() != "nan" else "—"
            
            fecha_produccion_lote = str(lote_data.get("Fecha_Produccion", ""))[:10]
            
            # Panel informativo completo: Código + Producto + Fecha
            st.info(f"**📦 {producto_lote}** &nbsp;&nbsp;|&nbsp;&nbsp; **🔖 Código:** `{codigo_producto}` &nbsp;&nbsp;|&nbsp;&nbsp; **📅 Producción:** {fecha_produccion_lote}")
            
            col_i1, col_i2, col_i3 = st.columns(3)
            col_i1.metric("🏷️ Costo/kg", f"${costo_unitario_lote:,.2f}")
            col_i2.metric("📊 Stock Disponible", f"{stock_disponible_kg:.3f} kg")
            if cantidad_envases_lote > 0:
                env_disp = int(((stock_disponible_kg * 1000.0) + 1e-6) / gramaje_envase) if gramaje_envase > 0 else 0
                col_i3.metric("🎁 Envases Disponibles", f"{env_disp} ({gramaje_envase}g)")
            else:
                col_i3.metric("🎁 Envases", "Sin fraccionar")

            # --- PANEL DE SELECCIÓN DE PRECIOS Y MODO ---
            st.markdown("#### 3. Configuración de Venta")
            col_li1, col_li2 = st.columns(2)
            tipo_lista = col_li1.radio("Lista de Precios", ["Minorista", "Mayorista"], horizontal=True, key="tipo_lista_v6")
            
            tiene_envases = cantidad_envases_lote > 0 and gramaje_envase > 0
            modo_venta = col_li2.radio("Modo de Venta", ["Por Envases", "Por Kilogramos"] if tiene_envases else ["Por Kilogramos"], horizontal=True, key="modo_venta_v6")

            # Sincronizar metadatos del borrador si hay items en el carrito
            if st.session_state.get("carrito"):
                _guardar_carrito_activo(st.session_state["carrito"], cliente_sel, vendedor_sel, forma_pago, tipo_lista)
            
            # Obtener precios guardados de la receta usando el ID (más robusto que el nombre)
            rid_lote = lote_data.get("Id_Receta")
            receta_match = df_r[df_r["Id"] == rid_lote]
            
            if receta_match.empty:
                # Fallback por nombre si el ID falla por alguna razón (ej: lotes viejos sin ID)
                producto_lote_clean = " ".join(str(producto_lote).lower().split())
                receta_match = df_r[df_r["Nombre"].apply(lambda x: " ".join(str(x).lower().split())) == producto_lote_clean]
            
            if receta_match.empty:
                st.error(f"❌ No se encontró la receta original para el producto '{producto_lote}'. Verifique que no haya sido eliminada.")
                return

            receta_info = receta_match.iloc[0]
            p_min = _parse_float(receta_info.get("Precio_Venta", 0))
            p_may = _parse_float(receta_info.get("Precio_Mayorista", 0))
            p_pvp_sug = _parse_float(receta_info.get("PVP_Sugerido", 0))
            if p_pvp_sug <= 0:
                p_pvp_sug = p_min
            
            # Sugerir precio base según lista
            p_sugerido_unit = p_min if tipo_lista == "Minorista" else p_may
            

            st.markdown("##### 🛒 Detalle del Producto")
            col_v1, col_v2 = st.columns(2)
            
            # KEY DINÁMICA: Si cambia el producto, el lote, la lista o el modo, el widget se REGENERA con el valor sugerido.
            key_suffix = f"{producto_lote}_{lote_sel}_{tipo_lista}_{modo_venta}"

            if vendedor_sel == "Rojo Malbec (Directo)":
                if modo_venta == "Por Envases":
                    v_env = col_v1.number_input("Cantidad de Envases", min_value=1, step=1, key=f"v_env_{key_suffix}")
                    v_p_unit_final = col_v2.number_input("Precio por Envase ($)", value=float(p_sugerido_unit), min_value=0.0, step=10.0, key=f"v_p_unit_{key_suffix}")
                    v_cant = (v_env * gramaje_envase) / 1000
                    v_p_kg_final = (v_p_unit_final * 1000 / gramaje_envase) if gramaje_envase > 0 else 0
                    v_desc = f"{v_env} envases de {gramaje_envase}g"
                    v_unidades = int(v_env)
                    
                    precio_facturado_cliente = v_p_unit_final * v_env
                    comision_vendedor = 0.0
                    st.info(f"📋 **Desglose RM:** {v_env} un. x ${v_p_unit_final:,.2f} = **${precio_facturado_cliente:,.2f}** &nbsp;|&nbsp; 🏷️ **PVP Sugerido unitario:** ${p_pvp_sug:,.2f}")
                else:
                    p_sugerido_kg = (p_sugerido_unit * 1000 / gramaje_envase) if gramaje_envase > 0 else 0
                    v_cant = col_v1.number_input("Cantidad (KG)", min_value=0.001, max_value=float(max(stock_disponible_kg, 0.001)), step=0.1, key=f"v_cant_kg_{key_suffix}")
                    v_p_kg_final = col_v2.number_input("Precio por KG ($)", value=float(p_sugerido_kg), min_value=0.0, step=10.0, key=f"v_pkg_{key_suffix}")
                    v_p_unit_final = v_p_kg_final
                    v_desc = f"{v_cant:.3f} KG"
                    v_unidades = int(round((v_cant * 1000) / gramaje_envase)) if gramaje_envase > 0 else 1
                    
                    precio_facturado_cliente = v_p_kg_final * v_cant
                    comision_vendedor = 0.0
                    st.info(f"📋 **Desglose RM:** {v_cant:.3f} KG x ${v_p_kg_final:,.2f} = **${precio_facturado_cliente:,.2f}**")
            else:
                # MODO PREVENTISTA (Doble Precio)
                col_v1.empty(); col_v2.empty()
                c_a, c_b, c_c = st.columns(3)
                if modo_venta == "Por Envases":
                    v_env = c_a.number_input("Cant. Envases", min_value=1, step=1, key=f"v_env_{key_suffix}")
                    v_p_unit_final = c_b.number_input("Precio RM (Base)", value=float(p_sugerido_unit), help="Lo que rinde a Rojo Malbec", step=10.0, key=f"v_p_unit_{key_suffix}")
                    v_p_cliente = c_c.number_input("Precio Remito (Cliente)", value=float(p_sugerido_unit*1.3), help="Lo que se cobra al cliente", step=10.0, key=f"v_p_cli_{key_suffix}")
                    
                    v_cant = (v_env * gramaje_envase) / 1000
                    v_p_kg_final = (v_p_unit_final * 1000 / gramaje_envase) if gramaje_envase > 0 else 0
                    v_desc = f"{v_env} envases de {gramaje_envase}g"
                    v_unidades = int(v_env)
                    
                    precio_facturado_cliente = v_p_cliente * v_env
                    ingreso_rm = v_p_unit_final * v_env
                    comision_vendedor = precio_facturado_cliente - ingreso_rm
                    st.info(f"📋 **Facturado:** ${precio_facturado_cliente:,.2f} | 🏭 **Para RM:** ${ingreso_rm:,.2f} | 🤝 **Comisión:** ${comision_vendedor:,.2f} | 🏷️ **PVP Sug.:** ${p_pvp_sug:,.2f}")
                else:
                    p_sugerido_kg = (p_sugerido_unit * 1000 / gramaje_envase) if gramaje_envase > 0 else 0
                    v_cant = c_a.number_input("Cantidad (KG)", min_value=0.001, max_value=float(max(stock_disponible_kg, 0.001)), step=0.1, key=f"v_cant_kg_{key_suffix}")
                    v_p_kg_final = c_b.number_input("Precio Base KG", value=float(p_sugerido_kg), step=10.0, key=f"v_pkg_{key_suffix}")
                    v_p_cliente_kg = c_c.number_input("Precio Remito KG", value=float(p_sugerido_kg*1.3), step=10.0, key=f"v_p_cli_kg_{key_suffix}")
                    v_p_unit_final = v_p_kg_final
                    v_desc = f"{v_cant:.3f} KG"
                    v_unidades = int(round((v_cant * 1000) / gramaje_envase)) if gramaje_envase > 0 else 1
                    
                    precio_facturado_cliente = v_p_cliente_kg * v_cant
                    ingreso_rm = v_p_kg_final * v_cant
                    comision_vendedor = precio_facturado_cliente - ingreso_rm
                    st.info(f"📋 **Facturado:** ${precio_facturado_cliente:,.2f} | 🏭 **Para RM:** ${ingreso_rm:,.2f} | 🤝 **Comisión:** ${comision_vendedor:,.2f}")

            item_subtotal = v_cant * v_p_kg_final # Ingreso para RM
            
            if st.button("➕ AGREGAR AL CARRITO", use_container_width=True, type="primary"):
                if v_cant > stock_disponible_kg:
                    st.error("Stock insuficiente.")
                elif v_cant > 0:
                    p_unit_cliente = (precio_facturado_cliente / v_unidades) if v_unidades > 0 else precio_facturado_cliente
                    item_carrito = {
                        "Producto": producto_lote,
                        "Lote": lote_sel,
                        "Descripción": v_desc,
                        "Unidades": int(max(v_unidades, 1)),
                        "Cant_KG": float(v_cant),
                        "Precio_Unit": float(p_unit_cliente),
                        "PVP_Sugerido": float(p_pvp_sug),
                        "Precio_KG": float(v_p_kg_final),
                        "Subtotal": float(item_subtotal), # Para RM
                        "Costo_KG": float(costo_unitario_lote),
                        "Vendedor": vendedor_sel,
                        "Precio_Facturado_Cliente": float(precio_facturado_cliente),
                        "Comision_Vendedor": float(comision_vendedor),
                        "Estado_Comision": "Pagada" if vendedor_sel == "Rojo Malbec (Directo)" else "Pendiente"
                    }
                    st.session_state["carrito"].append(item_carrito)
                    _guardar_carrito_activo(st.session_state["carrito"], cliente_sel, vendedor_sel, forma_pago, tipo_lista)
                    st.session_state.pop("_aviso_borrador_recuperado", None)
                    st.toast(f"✅ {producto_lote} agregado y autoguardado")
                    st.rerun()
                else:
                    st.error("Verifique cantidad.")

            # --- VISTA DEL CARRITO (CON EDICIÓN / CAMBIO DE PRODUCTO INLINE) ---
            if st.session_state["carrito"]:
                st.markdown("---")
                st.markdown(f"### 🧾 Resumen de Venta: {cliente_sel}")

                # Lista ordenada de productos para el selector de cambio rápido en carrito
                prods_con_lote = sorted(
                    df_lp["Producto"].dropna().unique().tolist(),
                    key=lambda p: (_detectar_familia_venta(p)[0], str(p).lower())
                )
                
                total_unidades_cart = 0
                edit_idx_actual = st.session_state.get("_edit_cart_idx", None)

                for i, item in enumerate(st.session_state["carrito"]):
                    col_it1, col_it2, col_it3, col_it4, col_it5, col_it6 = st.columns([2.2, 1.4, 1.3, 1.1, 0.45, 0.45])
                    col_it1.write(f"**{item['Producto']}**")
                    col_it2.write(f"{item['Descripción']}")
                    
                    precio_mostrar = _parse_float(item.get("Precio_Facturado_Cliente", item.get("Subtotal", 0)))
                    unid_item = int(item.get("Unidades", 0))
                    if unid_item <= 0:
                        unid_item = 1
                    total_unidades_cart += unid_item
                    p_unit_item = _parse_float(item.get("Precio_Unit", precio_mostrar / unid_item))
                    pvp_sug_item = _parse_float(item.get("PVP_Sugerido", 0))
                    
                    col_it3.write(f"Unit: ${p_unit_item:,.0f}" + (f" *(PVP: ${pvp_sug_item:,.0f})*" if pvp_sug_item > 0 else ""))
                    col_it4.write(f"**${precio_mostrar:,.2f}**")
                    
                    if col_it5.button("✏️", key=f"edit_cart_btn_{i}", help="Cambiar este producto o modificar su cantidad"):
                        st.session_state["_edit_cart_idx"] = None if edit_idx_actual == i else i
                        st.rerun()

                    if col_it6.button("❌", key=f"del_cart_{i}", help="Quitar del carrito"):
                        st.session_state["carrito"].pop(i)
                        st.session_state["_edit_cart_idx"] = None
                        _guardar_carrito_activo(st.session_state["carrito"], cliente_sel, vendedor_sel, forma_pago, tipo_lista)
                        st.rerun()

                    if edit_idx_actual == i:
                        with st.container():
                            ce1, ce2, ce3, ce4 = st.columns([2.5, 1, 1, 0.8])
                            idx_prod_def = prods_con_lote.index(item["Producto"]) if item["Producto"] in prods_con_lote else 0
                            nuevo_prod_cart = ce1.selectbox(
                                "Cambiar producto por:",
                                prods_con_lote,
                                index=idx_prod_def,
                                format_func=lambda p: f"{p}  [{_detectar_familia_venta(p)[1]}]",
                                key=f"sel_swap_prod_{i}"
                            )
                            nueva_cant_cart = ce2.number_input("Cant. Envases", min_value=1, value=int(unid_item), step=1, key=f"num_swap_cant_{i}")
                            if ce3.button("💾 Guardar", key=f"save_swap_{i}", type="primary", use_container_width=True):
                                p_override = p_unit_item if nuevo_prod_cart == item["Producto"] else None
                                nuevo_it, _ = _armar_item_carrito_desde_producto(
                                    nuevo_prod_cart, int(nueva_cant_cart),
                                    df_lp, df_v, df_r, tipo_lista, vendedor_sel,
                                    precio_unit_override=p_override
                                )
                                if nuevo_it is not None:
                                    st.session_state["carrito"][i] = nuevo_it
                                    st.session_state["_edit_cart_idx"] = None
                                    _guardar_carrito_activo(st.session_state["carrito"], cliente_sel, vendedor_sel, forma_pago, tipo_lista)
                                    st.toast(f"✅ Modificado: {nuevo_prod_cart} ({nueva_cant_cart} un.)")
                                    st.rerun()
                            if ce4.button("Cancelar", key=f"cancel_swap_{i}", use_container_width=True):
                                st.session_state["_edit_cart_idx"] = None
                                st.rerun()

                df_cart = pd.DataFrame(st.session_state["carrito"])
                total_venta = df_cart["Precio_Facturado_Cliente"].sum() if "Precio_Facturado_Cliente" in df_cart.columns else df_cart["Subtotal"].sum()
                st.markdown(f"#### 📦 Cantidad Total: **{total_unidades_cart} envases** &nbsp;&nbsp;|&nbsp;&nbsp; 💰 TOTAL A PAGAR (Cliente): **$ {total_venta:,.2f}**")
                
                col_acc1, col_acc2, col_acc3 = st.columns([1, 1, 1.4])
                
                if col_acc1.button("🗑️ Vaciar Carrito", use_container_width=True):
                    st.session_state["carrito"] = []
                    st.session_state.pop("_aviso_borrador_recuperado", None)
                    _guardar_carrito_activo([])
                    st.rerun()

                if col_acc2.button("⏸️ Dejar en Espera", use_container_width=True, help="Pausa este pedido para cargar otra venta urgente y retomarlo más tarde"):
                    b_data = _load_borradores()
                    b_data["en_espera"].append({
                        "id": f"ESP-{datetime.now().strftime('%H%M%S')}",
                        "cliente": cliente_sel,
                        "vendedor": vendedor_sel,
                        "forma_pago": forma_pago,
                        "tipo_lista": tipo_lista,
                        "items": st.session_state["carrito"],
                        "fecha": datetime.now().strftime("%d/%m %H:%M")
                    })
                    b_data["activo"] = {}
                    _save_borradores(b_data)
                    st.session_state["carrito"] = []
                    st.session_state.pop("_aviso_borrador_recuperado", None)
                    st.toast(f"⏸️ Pedido de {cliente_sel} guardado en espera")
                    st.rerun()
                
                if col_acc3.button("🚀 CONFIRMAR VENTA COMPLETA", type="primary", use_container_width=True):
                    # FIX BUG #1: Remito_ID con timestamp (evita duplicados)
                    now_dt = datetime.now()
                    remito_id = f"REM-{now_dt.strftime('%y%m%d-%H%M%S')}"
                    fecha_venta_str = now_dt.strftime("%Y-%m-%d %H:%M:%S")
                    
                    nuevas_ventas = []
                    for item in st.session_state["carrito"]:
                        ganancia = item["Cant_KG"] * (item["Precio_KG"] - item["Costo_KG"])
                        nueva_v = {
                            "UUID": str(uuid.uuid4()),
                            "Remito_ID": remito_id,
                            "Lote_Produccion": item["Lote"],
                            "Producto": item["Producto"],
                            "Cliente": cliente_sel,
                            "Forma_Pago": forma_pago,
                            "Cantidad_Vendida_KG": float(item["Cant_KG"]),
                            "Precio_Venta_Unitario_KG": float(item["Precio_KG"]),
                            "Precio_Total": float(item["Subtotal"]),
                            "Ganancia_Neta": float(ganancia),
                            "Fecha_Venta": fecha_venta_str,
                            "Vendedor": item.get("Vendedor", "Rojo Malbec (Directo)"),
                            "Precio_Facturado_Cliente": item.get("Precio_Facturado_Cliente", float(item["Subtotal"])),
                            "Comision_Vendedor": item.get("Comision_Vendedor", 0.0),
                            "Estado_Comision": item.get("Estado_Comision", "N/A")
                        }
                        nuevas_ventas.append(nueva_v)
                    
                    df_nuevas_ventas = pd.DataFrame(nuevas_ventas)
                    cols_sheet = [c for c in df_nuevas_ventas.columns if c != "Producto"]
                    append_data("ventas", df_nuevas_ventas[cols_sheet])
                    
                    # Generar PDF del remito para descarga inmediata
                    try:
                        pdf_fast = _generar_remito_pdf_bytes(
                            remito_id, cliente_sel, fecha_venta_str[:16], forma_pago,
                            df_nuevas_ventas, total_venta, df_lp, df_r
                        )
                    except Exception:
                        pdf_fast = None

                    st.session_state["ultimo_remito_pdf"] = {
                        "id": remito_id,
                        "cliente": cliente_sel,
                        "total": total_venta,
                        "unidades": total_unidades_cart,
                        "bytes": pdf_fast
                    }

                    # Forzar recarga del session_state para evitar rebote
                    st.session_state["ventas"] = load_data("ventas")
                    st.session_state["carrito"] = []
                    st.session_state.pop("_aviso_borrador_recuperado", None)
                    _guardar_carrito_activo([])
                    st.rerun()

    # 5.3. Reporte de Ganancias
    with tab_ganancia:
        c_tit, c_btn = st.columns([3, 1])
        with c_tit:
            st.markdown("### 📈 Reporte Comercial, Ranking y Historial")
        with c_btn:
            st.link_button("🧾 Facturar en ARCA", "https://www.afip.gob.ar/", use_container_width=True)
        if not df_v.empty:
            df_rep = _enriquecer_dataframe_ventas(df_v, df_lp, df_r)

            df_comercial = df_rep[df_rep["Tipo_Movimiento"] == "🛒 Venta Comercial"].copy()
            df_regalos = df_rep[df_rep["Tipo_Movimiento"] == "🎁 Regalo / Degustación"].copy()
            df_mermas = df_rep[df_rep["Tipo_Movimiento"] == "🗑️ Descarte / Merma"].copy()

            # Métricas Premium (sobre Ventas Comerciales reales)
            c1, c2, c3, c4 = st.columns(4)
            total_ingresos = float(df_comercial["Precio_Total"].sum()) if not df_comercial.empty else 0.0
            total_ganancia = float(df_comercial["Ganancia_Neta"].sum()) if not df_comercial.empty else 0.0
            margen_promedio = (total_ganancia / total_ingresos * 100) if total_ingresos > 0 else 0.0
            total_env_vendidos = int(df_comercial["Envases"].sum()) if not df_comercial.empty else 0

            c1.metric("Ingresos Comerciales", f"$ {total_ingresos:,.2f}")
            c2.metric("Ganancia Neta Comercial", f"$ {total_ganancia:,.2f}")
            c3.metric("Margen Promedio", f"{margen_promedio:,.1f}%")
            c4.metric("Envases Vendidos", f"{total_env_vendidos:,d} env")

            if not df_regalos.empty or not df_mermas.empty:
                reg_env = int(df_regalos["Envases"].sum()) if not df_regalos.empty else 0
                reg_costo = abs(float(df_regalos["Ganancia_Neta"].sum())) if not df_regalos.empty else 0.0
                mer_env = int(df_mermas["Envases"].sum()) if not df_mermas.empty else 0
                mer_costo = abs(float(df_mermas["Ganancia_Neta"].sum())) if not df_mermas.empty else 0.0
                st.caption(
                    f"🎁 **Regalos / Degustaciones:** {reg_env} env (Costo ref: $ {reg_costo:,.0f})  ·  "
                    f"🗑️ **Descartes / Mermas:** {mer_env} env (Costo ref: $ {mer_costo:,.0f}) — *Excluidos de ventas comerciales.*"
                )

            # --- RANKING DE PRODUCTOS MÁS VENDIDOS ---
            st.divider()
            _render_ranking_productos_vendidos(df_comercial, df_regalos, df_mermas)

            # --- PANEL DE LIQUIDACIÓN DE COMISIONES ---
            st.divider()
            st.markdown("#### 🤝 Liquidación de Vendedores")
            vendedores_no_comision = {
                "Rojo Malbec (Directo)",
                "Feria",
                "B2B POS",
                "Ajuste Stock (Regalo)",
                "Ajuste Stock (Descarte)",
            }
            df_comisiones = df_comercial[~df_comercial["Vendedor"].isin(vendedores_no_comision)]
            if not df_comisiones.empty:
                liq = df_comisiones.groupby("Vendedor").agg(
                    Ventas_Totales_Facturadas=('Precio_Facturado_Cliente', 'sum'),
                    Ingreso_RM=('Precio_Total', 'sum'),
                    Comision_Total=('Comision_Vendedor', 'sum')
                ).reset_index()
                
                st.dataframe(liq.style.format({
                    'Ventas_Totales_Facturadas': '${:,.2f}',
                    'Ingreso_RM': '${:,.2f}',
                    'Comision_Total': '${:,.2f}'
                }), use_container_width=True, hide_index=True)
            else:
                st.info("No hay ventas registradas por preventistas externos todavía.")
            
            st.divider()
            st.markdown("#### 📄 Historial de Remitos")
            st.info("Cada remito agrupa todos los productos vendidos en una misma transacción. Puede anular remitos completos o descargar el PDF.")

            # Asignar Remito_ID a ventas antiguas que no lo tengan
            if "Remito_ID" not in df_rep.columns:
                df_rep["Remito_ID"] = ""
            df_rep["Remito_ID"] = df_rep["Remito_ID"].fillna("").astype(str)
            # Ventas sin remito: agrupar por Cliente + Fecha_Venta como fallback
            sin_remito = df_rep[df_rep["Remito_ID"].isin(["", "nan"])].copy()
            if not sin_remito.empty:
                sin_remito["Remito_ID"] = sin_remito.apply(
                    lambda r: f"PRE-{r['Cliente'][:3].upper()}-{str(r['Fecha_Venta'])[:10].replace('-','')}", axis=1
                )
                df_rep.update(sin_remito)
            
            # Agrupar por Remito_ID
            remitos = df_rep.groupby("Remito_ID").agg(
                Cliente=('Cliente', 'first'),
                Vendedor=('Vendedor', 'first'),
                Forma_Pago=('Forma_Pago', 'first'),
                Fecha=('Fecha_Venta', 'first'),
                Total_Ingreso_RM=('Precio_Total', 'sum'),
                Total_Facturado=('Precio_Facturado_Cliente', 'sum'),
                Comision_Remito=('Comision_Vendedor', 'sum'),
                Ganancia=('Ganancia_Neta', 'sum'),
                Kg_Total=('Cantidad_Vendida_KG', 'sum'),
                Cant_Items=('UUID', 'count')
            ).sort_values("Fecha", ascending=False).reset_index()
            
            for _, rem in remitos.iterrows():
                rem_id = rem["Remito_ID"]
                fecha_corta = str(rem['Fecha'])[:16]
                
                vendedor_badge = f"👤 {rem['Vendedor']}"
                
                with st.expander(f"📄 **{rem_id}** — {rem['Cliente']} — {fecha_corta} — {rem['Cant_Items']} items — **${rem['Total_Facturado']:,.2f}**"):
                    # Detalle de items del remito
                    items_rem = df_rep[df_rep["Remito_ID"] == rem_id].copy()
                    
                    st.markdown(f"**Cliente:** {rem['Cliente']} &nbsp;&nbsp;|&nbsp;&nbsp; {vendedor_badge} &nbsp;&nbsp;|&nbsp;&nbsp; **Pago:** {rem['Forma_Pago']} &nbsp;&nbsp;|&nbsp;&nbsp; **Fecha:** {fecha_corta}")
                    st.markdown("---")
                    
                    # Tabla de productos
                    total_envases_hist = 0
                    for _, item in items_rem.iterrows():
                        prod_name = str(item.get('Producto', '—'))
                        prod_name_limpio = " ".join(prod_name.lower().split())
                        
                        # Buscar Gramaje para envases (prioriza lote, luego receta/ref ya enriquecida)
                        lote_prod = str(item.get('Lote_Produccion', ''))
                        df_lp_match = df_lp[df_lp['Lote_Produccion'] == lote_prod]
                        gramaje = _parse_float(item.get('Gramaje_Ref', 100.0), 100.0)
                        if not df_lp_match.empty:
                            g_val = df_lp_match.iloc[0].get('Gramaje_Por_Envase', 0)
                            if pd.notna(g_val) and float(g_val) > 0:
                                gramaje = float(g_val)
                                
                        # Buscar Código de Barra y PVP Sugerido
                        df_r_match = df_r[df_r['Nombre'].apply(lambda x: " ".join(str(x).lower().split())) == prod_name_limpio]
                        codigo_barra = ""
                        pvp_sug_hist = 0.0
                        if not df_r_match.empty:
                            r_row = df_r_match.iloc[0]
                            c_val = r_row.get('Codigo', '')
                            if pd.notna(c_val) and str(c_val).strip() != 'nan':
                                codigo_barra = str(c_val).strip()
                            pvp_sug_hist = _parse_float(r_row.get('PVP_Sugerido', 0))
                            if pvp_sug_hist <= 0:
                                pvp_sug_hist = _parse_float(r_row.get('Precio_Venta', 0))
                        if not codigo_barra:
                            codigo_barra = f"L {prod_name[:4].upper()}"
                            
                        # Calcular envases
                        kg_totales = float(item['Cantidad_Vendida_KG'])
                        envases = int(round((kg_totales * 1000) / gramaje)) if gramaje > 0 else 0
                        if envases == 0: envases = 1
                        total_envases_hist += envases
                        
                        precio_item = _parse_float(item.get('Precio_Facturado_Cliente', item['Precio_Total']))
                        p_unit_hist = precio_item / envases if envases > 0 else precio_item
                        
                        col_p, col_c, col_e, col_u, col_t = st.columns([2.6, 1.4, 0.9, 1.8, 1.1])
                        col_p.write(f"**{prod_name}**")
                        col_c.write(f"Cód: `{codigo_barra}`")
                        col_e.write(f"**{envases} un.**")
                        col_u.write(f"Unit: ${p_unit_hist:,.0f} *(PVP: ${pvp_sug_hist:,.0f})*")
                        col_t.write(f"**${precio_item:,.2f}**")
                    
                    st.markdown("---")
                    
                    # Totales del remito (Nueva lógica 3 renglones)
                    if rem['Comision_Remito'] > 0:
                        st.info(f"📦 **Total Envases:** {total_envases_hist} un. &nbsp;&nbsp;|&nbsp;&nbsp; 🧾 **Total Facturado al Cliente:** ${rem['Total_Facturado']:,.2f} &nbsp;&nbsp;|&nbsp;&nbsp; 🏭 **Ingreso RM:** ${rem['Total_Ingreso_RM']:,.2f} &nbsp;&nbsp;|&nbsp;&nbsp; 🤝 **Comisión Vendedor:** ${rem['Comision_Remito']:,.2f}")
                    else:
                        st.info(f"📦 **Total Envases:** {total_envases_hist} un. &nbsp;&nbsp;|&nbsp;&nbsp; 🧾 **Total Facturado / Ingreso RM:** ${rem['Total_Facturado']:,.2f}")
                        
                    col_tot1, col_tot2 = st.columns(2)
                    col_tot1.metric("📦 Total KG / Unidades", f"{rem['Kg_Total']:.3f} kg ({total_envases_hist} un.)")
                    col_tot2.metric("📈 Ganancia Neta RM", f"${rem['Ganancia']:,.2f}")
                    
                    # Botones de acción
                    col_btn1, col_btn2, col_btn3 = st.columns(3)
                    
                    # Botón PDF
                    if FPDF is not None:
                        if col_btn1.button("📥 Descargar Remito PDF", key=f"pdf_{rem_id}", use_container_width=True):
                            try:
                                pdf_bytes = _generar_remito_pdf_bytes(
                                    rem_id, rem["Cliente"], fecha_corta, rem["Forma_Pago"],
                                    items_rem, rem["Total_Facturado"], df_lp, df_r
                                )
                                st.download_button(
                                    "⬇️ Descargar PDF",
                                    data=pdf_bytes,
                                    file_name=f"{rem_id}.pdf",
                                    mime="application/pdf",
                                    key=f"dl_{rem_id}"
                                )
                            except Exception as e:
                                st.error(f"Error generando PDF del remito: {e}")

                    # Botón Reabrir / Modificar Remito en el Carrito
                    if col_btn2.button("✏️ Modificar en Carrito", key=f"reopen_rem_{rem_id}", use_container_width=True, help="Devuelve este remito al Carrito de Ventas para cambiar productos o cantidades y volver a confirmar"):
                        items_reabiertos = []
                        for _, item in items_rem.iterrows():
                            p_nom = str(item.get("Producto", ""))
                            lote_p = str(item.get("Lote_Produccion", ""))
                            df_lp_m = df_lp[df_lp["Lote_Produccion"] == lote_p]
                            gram_p = 1000.0
                            costo_p = 0.0
                            if not df_lp_m.empty:
                                g_v = _parse_float(df_lp_m.iloc[0].get("Gramaje_Por_Envase", 0))
                                if g_v > 0:
                                    gram_p = g_v
                                costo_p = _parse_float(df_lp_m.iloc[0].get("Costo_Unitario_KG", 0))
                            kg_v = _parse_float(item.get("Cantidad_Vendida_KG", 0))
                            unid_v = int(round((kg_v * 1000.0) / gram_p)) if gram_p > 0 else 1
                            if unid_v <= 0:
                                unid_v = 1
                            sub_rm = _parse_float(item.get("Precio_Total", 0))
                            fact_cli = _parse_float(item.get("Precio_Facturado_Cliente", sub_rm))
                            p_unit_c = fact_cli / unid_v if unid_v > 0 else fact_cli
                            p_kg_c = _parse_float(item.get("Precio_Venta_Unitario_KG", (sub_rm / kg_v if kg_v > 0 else 0)))

                            # Buscar PVP Sugerido
                            p_nom_clean = " ".join(p_nom.lower().split())
                            df_r_m = df_r[df_r["Nombre"].apply(lambda x: " ".join(str(x).lower().split())) == p_nom_clean]
                            pvp_s = 0.0
                            if not df_r_m.empty:
                                pvp_s = _parse_float(df_r_m.iloc[0].get("PVP_Sugerido", 0))
                                if pvp_s <= 0:
                                    pvp_s = _parse_float(df_r_m.iloc[0].get("Precio_Venta", 0))

                            items_reabiertos.append({
                                "Producto": p_nom,
                                "Lote": lote_p,
                                "Descripción": f"{unid_v} envases de {gram_p:g}g",
                                "Unidades": unid_v,
                                "Cant_KG": float(kg_v),
                                "Precio_Unit": float(p_unit_c),
                                "PVP_Sugerido": float(pvp_s),
                                "Precio_KG": float(p_kg_c),
                                "Subtotal": float(sub_rm),
                                "Costo_KG": float(costo_p),
                                "Vendedor": str(item.get("Vendedor", rem["Vendedor"])),
                                "Precio_Facturado_Cliente": float(fact_cli),
                                "Comision_Vendedor": _parse_float(item.get("Comision_Vendedor", 0)),
                                "Estado_Comision": str(item.get("Estado_Comision", "Pagada"))
                            })

                        uuids_remito = items_rem['UUID'].tolist()
                        df_v_new = df_v[~df_v['UUID'].isin(uuids_remito)]
                        save_data("ventas", df_v_new)
                        st.session_state["ventas"] = load_data("ventas")
                        st.session_state["carrito"] = items_reabiertos
                        st.session_state["venta_cliente_sel"] = rem["Cliente"]
                        st.session_state["venta_vendedor_sel"] = rem["Vendedor"]
                        st.session_state["venta_forma_pago_sel"] = rem["Forma_Pago"]
                        _guardar_carrito_activo(items_reabiertos, rem["Cliente"], rem["Vendedor"], rem["Forma_Pago"], "Mayorista")
                        st.success(f"✅ Remito {rem_id} reabierto en el Carrito. Andá a la pestaña '💰 Registrar Venta' para hacer el cambio y volver a confirmar.")
                        st.rerun()
                    
                    # Botón anular remito completo
                    if col_btn3.button("🗑️ Anular Remito Completo", key=f"del_rem_{rem_id}", type="secondary", use_container_width=True):
                        uuids_remito = items_rem['UUID'].tolist()
                        df_v_new = df_v[~df_v['UUID'].isin(uuids_remito)]
                        save_data("ventas", df_v_new)
                        st.session_state["ventas"] = load_data("ventas")
                        st.success(f"Remito {rem_id} anulado. Se devolvieron los kg al stock.")
                        st.rerun()
        else:
            st.info("No hay ventas registradas aún.")
