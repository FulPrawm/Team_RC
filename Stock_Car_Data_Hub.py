import os
import streamlit as st

from auth import require_password

# ======================================
# Password Gate (password in st.secrets["app_password"])
# ======================================

require_password()

# ======================================
# Imports (only after auth)
# ======================================

from Data.Y25.Stock_Car_2025_Race_Data import show as show_race_2025
from Data.Y25.Stock_Car_2025_Practice_Data import show as show_practice_2025
from Data.Y25.Stock_Car_2025_Round_Analysis import show as show_round_2025
from Data.Y25.Stock_Car_2025_Season_Analysis import show as show_season_2025
from Data.Y25.Stock_Car_2025_Season_Pace import show as show_pace_2025
from Data.Y26.Stock_Car_2026_Race_Data import show as show_race_2026
from Data.Y26.Stock_Car_2026_Practice_Data import show as show_practice_2026
from Data.Y26.Stock_Car_2026_Round_Analysis import show as show_round_2026
from Data.Y26.Stock_Car_2026_Season_Analysis import show as show_season_2026
from Data.Y26.Stock_Car_2026_Season_Pace import show as show_pace_2026

# ======================================
# Sidebar Configuration Panel
# ======================================

st.title("Sistema de Análise de Corridas")

with st.sidebar:
    st.header("Configuração da Sessão")

    year_options = ["Selecione um ano...", "2025", "2026"]
    selected_year = st.selectbox("Escolha o ano:", year_options)

    session_options = ["Selecione uma sessão...", "Dados de Corrida", "Dados de Treino", "Análise da Etapa", "Análise da Temporada", "Ritmo da Temporada"]
    selected_session = st.selectbox("Escolha a sessão:", session_options)

# ======================================
# Navigation Logic
# ======================================

if selected_year == "Selecione um ano...":
    st.info("Por favor, selecione um ano para iniciar a análise.")

elif selected_session == "Selecione uma sessão...":
    st.warning("Por favor, selecione um tipo de sessão.")

else:
    if selected_year == "2025":
        if selected_session == "Dados de Corrida":
            show_race_2025()
        elif selected_session == "Dados de Treino":
            show_practice_2025()
        elif selected_session == "Análise da Etapa":
            show_round_2025()
        elif selected_session == "Análise da Temporada":
            show_season_2025()
        elif selected_session == "Ritmo da Temporada":
            show_pace_2025()

    elif selected_year == "2026":
        if selected_session == "Dados de Corrida":
            show_race_2026()
        elif selected_session == "Dados de Treino":
            show_practice_2026()
        elif selected_session == "Análise da Etapa":
            show_round_2026()
        elif selected_session == "Análise da Temporada":
            show_season_2026()
        elif selected_session == "Ritmo da Temporada":
            show_pace_2026()
