# modules/styles.py
import streamlit as st

# Paleta oficial Rojo Malbec Lab (armonizada con el Vademécum Privado)
COLOR_BG = "#141416"
COLOR_SURFACE = "#1c1c1e"
COLOR_SURFACE_2 = "#232329"
COLOR_BORDER = "#2e2e36"
COLOR_PRIMARY = "#9e1b32"
COLOR_PRIMARY_HOVER = "#b9213c"
COLOR_GOLD = "#d4af37"
TEXT_COLOR = "#f4f4f5"
TEXT_MUTED = "#a1a1aa"


def apply_styles():
    """Aplica el Design System oscuro Rojo Malbec Lab en todo el ERP."""
    st.markdown(
        f"""
        <style>
            :root {{
                --rm-bg: {COLOR_BG};
                --rm-surface: {COLOR_SURFACE};
                --rm-surface-2: {COLOR_SURFACE_2};
                --rm-border: {COLOR_BORDER};
                --rm-primary: {COLOR_PRIMARY};
                --rm-gold: {COLOR_GOLD};
                --rm-text: {TEXT_COLOR};
                --rm-muted: {TEXT_MUTED};
            }}

            html, body, .stApp, [data-testid="stAppViewContainer"] {{
                background-color: {COLOR_BG} !important;
                color: {TEXT_COLOR} !important;
                color-scheme: dark;
            }}

            [data-testid="stHeader"] {{
                background-color: rgba(20, 20, 22, 0.90) !important;
                backdrop-filter: blur(8px);
                border-bottom: 1px solid {COLOR_BORDER};
            }}

            [data-testid="stSidebar"], [data-testid="stSidebar"] > div:first-child {{
                background-color: #18181b !important;
                border-right: 1px solid {COLOR_BORDER};
                color: {TEXT_COLOR} !important;
            }}

            h1 {{
                color: #ffffff !important;
                font-weight: 700 !important;
                letter-spacing: -0.01em;
            }}
            h2, h3 {{
                color: {COLOR_GOLD} !important;
                font-weight: 600 !important;
            }}
            h4, h5, h6 {{
                color: {TEXT_COLOR} !important;
            }}

            p, li, label, .stMarkdown, .stMarkdown p, .stCaption,
            [data-testid="stWidgetLabel"] p, [data-testid="stCaptionContainer"] {{
                color: {TEXT_COLOR} !important;
            }}
            [data-testid="stCaptionContainer"], .stCaption {{
                color: {TEXT_MUTED} !important;
            }}

            /* Botones secundarios (superficie sobria) y primarios (bordó Rojo Malbec) */
            .stButton > button:not([kind="primary"]),
            .stDownloadButton > button:not([kind="primary"]),
            .stLinkButton > a {{
                background-color: {COLOR_SURFACE_2} !important;
                color: {TEXT_COLOR} !important;
                border: 1px solid #383842 !important;
                border-radius: 8px !important;
                font-weight: 500 !important;
                transition: all 0.15s ease;
            }}
            .stButton > button:not([kind="primary"]):hover,
            .stDownloadButton > button:not([kind="primary"]):hover,
            .stLinkButton > a:hover {{
                border-color: {COLOR_GOLD} !important;
                background-color: #2b2b33 !important;
                color: #ffffff !important;
            }}

            .stButton > button[kind="primary"],
            [data-testid="stFormSubmitButton"] > button,
            .stDownloadButton > button[kind="primary"] {{
                background-color: {COLOR_PRIMARY} !important;
                color: #ffffff !important;
                border: 1px solid #bd2641 !important;
                border-radius: 8px !important;
                font-weight: 600 !important;
                transition: all 0.15s ease;
            }}
            .stButton > button[kind="primary"]:hover,
            [data-testid="stFormSubmitButton"] > button:hover,
            .stDownloadButton > button[kind="primary"]:hover {{
                background-color: {COLOR_PRIMARY_HOVER} !important;
                border-color: {COLOR_GOLD} !important;
                color: #ffffff !important;
            }}
            .stButton > button:disabled {{
                opacity: 0.45 !important;
            }}

            /* Inputs, selectores y áreas de texto uniformes */
            [data-baseweb="input"],
            [data-baseweb="base-input"],
            [data-baseweb="textarea"],
            [data-baseweb="select"] > div {{
                background-color: {COLOR_SURFACE_2} !important;
                border-color: #383842 !important;
                color: {TEXT_COLOR} !important;
                border-radius: 8px !important;
            }}
            [data-baseweb="input"] input,
            [data-baseweb="textarea"] textarea,
            [data-baseweb="select"] span,
            [data-baseweb="select"] input {{
                color: {TEXT_COLOR} !important;
                -webkit-text-fill-color: {TEXT_COLOR} !important;
                caret-color: {COLOR_GOLD} !important;
            }}
            [data-baseweb="popover"], ul[role="listbox"] {{
                background-color: {COLOR_SURFACE} !important;
                border: 1px solid {COLOR_BORDER} !important;
                color: {TEXT_COLOR} !important;
            }}
            li[role="option"]:hover {{
                background-color: #2a181e !important;
            }}

            /* Pestañas principales y secundarias */
            [data-baseweb="tab-list"] {{
                gap: 6px;
                border-bottom: 1px solid {COLOR_BORDER};
                padding-bottom: 4px;
            }}
            button[data-baseweb="tab"] {{
                background-color: transparent !important;
                color: {TEXT_MUTED} !important;
                border-radius: 8px 8px 0 0 !important;
                padding: 8px 14px !important;
                font-weight: 500 !important;
            }}
            button[data-baseweb="tab"][aria-selected="true"] {{
                background-color: {COLOR_SURFACE} !important;
                color: #ffffff !important;
                border-bottom: 2px solid {COLOR_GOLD} !important;
                font-weight: 700 !important;
            }}

            /* Métricas, expanders y alertas */
            [data-testid="stMetric"] {{
                background-color: {COLOR_SURFACE} !important;
                border: 1px solid {COLOR_BORDER} !important;
                border-radius: 10px !important;
                padding: 12px 14px !important;
            }}
            [data-testid="stMetricLabel"] p {{
                color: {TEXT_MUTED} !important;
                font-size: 0.82rem !important;
            }}
            [data-testid="stMetricValue"] {{
                color: #ffffff !important;
                font-weight: 700 !important;
            }}

            [data-testid="stExpander"] {{
                background-color: {COLOR_SURFACE} !important;
                border: 1px solid {COLOR_BORDER} !important;
                border-radius: 10px !important;
            }}
            [data-testid="stExpander"] summary,
            [data-testid="stExpander"] summary p {{
                color: {TEXT_COLOR} !important;
                font-weight: 600 !important;
            }}

            [data-testid="stAlert"] {{
                border-radius: 10px !important;
                border-width: 1px !important;
            }}
            [data-testid="stAlert"] p, [data-testid="stAlert"] li {{
                color: {TEXT_COLOR} !important;
            }}

            .stTable table {{
                background-color: {COLOR_SURFACE} !important;
                color: {TEXT_COLOR} !important;
            }}
            .stTable th {{
                background-color: #18181b !important;
                color: {COLOR_GOLD} !important;
                border-color: {COLOR_BORDER} !important;
            }}
            .stTable td {{
                border-color: {COLOR_BORDER} !important;
                color: {TEXT_COLOR} !important;
            }}

            hr {{
                border-color: {COLOR_BORDER} !important;
            }}
        </style>
        """,
        unsafe_allow_html=True,
    )
