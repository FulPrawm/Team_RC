import re
from pathlib import Path

import streamlit as st

from auth import require_password

# ======================================
# Password Gate (password in st.secrets["app_password"])
# ======================================

require_password()

# ======================================
# Imports (only after auth)
# ======================================

# One module per view, the same for every season: each one takes the year (see sc_shared.get_season).
from Data.Y26.Stock_Car_2026_Race_Data import show as show_race
from Data.Y26.Stock_Car_2026_Practice_Data import show as show_practice
from Data.Y26.Stock_Car_2026_Round_Analysis import show as show_round
from Data.Y26.Stock_Car_2026_Season_Pace import show as show_pace
from Data.Y26.Stock_Car_2026_Championship_View import show as show_championship

VIEWS = {
    "Dados de Corrida": show_race,
    "Dados de Treino": show_practice,
    "Análise da Etapa": show_round,
    "Ritmo da Temporada": show_pace,
    "Championship View": show_championship,
}


def available_years() -> list[str]:
    """Seasons with data in the repo: every Data/YXX folder with lap files or official documents.
    A new season (e.g. Data/Y27, created by the data update) shows up on its own."""
    data = Path(__file__).resolve().parent / "Data"
    years = []
    for d in data.glob("Y[0-9][0-9]"):
        if (d / "Excel_Files").is_dir() or (d / "Official").is_dir():
            years.append(2000 + int(re.sub(r"\D", "", d.name)))
    return [str(y) for y in sorted(years)]


# ======================================
# Sidebar Configuration Panel
# ======================================

st.title("Sistema de Análise de Corridas")

with st.sidebar:
    st.header("Configuração da Sessão")

    year_options = ["Selecione um ano...", *available_years()]
    selected_year = st.selectbox("Escolha o ano:", year_options)

    session_options = ["Selecione uma sessão...", *VIEWS]
    selected_session = st.selectbox("Escolha a sessão:", session_options)

# ======================================
# Navigation Logic
# ======================================

if selected_year == "Selecione um ano...":
    st.info("Por favor, selecione um ano para iniciar a análise.")

elif selected_session == "Selecione uma sessão...":
    st.warning("Por favor, selecione um tipo de sessão.")

else:
    VIEWS[selected_session](year=int(selected_year))
