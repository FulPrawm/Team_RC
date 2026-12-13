import streamlit as st

# Header image and title
st.image('header.png', use_container_width=True)
st.title('Instruções')
st.subheader('Dados por Ano e Sessão')

# Main data filtering information
st.info(
    "Nas páginas de Dados de Corrida, Dados de Treino e Análise da Etapa, "
    "o **Filtro** está sempre ativo e é controlado por dois sliders:\n"
    "- **Volta mais rápida da sessão (%):** mantém apenas as voltas dentro dessa porcentagem "
    "acima da volta mais rápida da sessão (padrão: 3%).\n"
    "- **Volta mais rápida de cada piloto (%):** mantém apenas as voltas dentro dessa porcentagem "
    "acima da volta mais rápida de cada piloto (padrão: 3%).\n\n"
    "Há também duas opções para marcar:\n"
    "- **Usar 10% (sessão) e 5% (piloto):** atalho que fixa os dois sliders nesses valores.\n"
    "- **Considerar apenas 50% das voltas filtradas de cada piloto:** após o filtro, mantém só as "
    "50% mais rápidas de cada piloto.\n\n"
    "A Volta 1 é sempre excluída da análise."
)

# Clarifying how 'Race' and 'Practice' pages differ
st.info(
    "**Nota sobre as páginas 'Dados de Corrida' vs. 'Dados de Treino':**\n"
    "- As visualizações são as mesmas nas duas páginas.\n"
    "- A diferença está no método de agregação dos dados:\n"
    "    - **Dados de Corrida:** os tempos de volta e velocidades são calculados pela média das voltas válidas.\n"
    "    - **Dados de Treino:** são usados apenas os melhores tempos e maiores velocidades de cada piloto."
)

# General description of the dashboard
st.markdown("""
### Visão Geral
Este painel fornece dados de desempenho de várias sessões de corrida, organizados por **ano** e tipo de sessão.

Antes de acessar os dados de Corrida ou Treino, o usuário deve selecionar o **ano** desejado na barra lateral.
Os anos aparecem sozinhos conforme existem dados no repositório (uma temporada nova, como 2027, entra assim que a
atualização automática gravar os primeiros arquivos dela).

Cada série de corrida tem uma página dedicada. Dados de uma série não podem ser analisados pela página de outra série.
""")

# Summary of the types of session analysis
st.subheader("Critérios de Análise da Sessão")
col1, col2 = st.columns(2)

with col1:
    st.markdown("#### Sessões de Corrida")
    st.markdown("- Dados processados usando **tempo médio** e **velocidade média** por piloto/equipe/fabricante.")
    st.markdown("- Buscam refletir o ritmo geral de corrida e a consistência.")

with col2:
    st.markdown("#### Sessões de Treino")
    st.markdown("- Dados processados usando o **melhor tempo** e a **maior velocidade** de cada piloto/equipe/fabricante.")
    st.markdown("- Buscam refletir o desempenho máximo em volta/setor único.")

# Optional section for explaining the charts
with st.expander("Como interpretar os gráficos"):
    st.write("- Todos os gráficos são baseados nos dados fornecidos pelo provedor de cronometragem da categoria (Stock Car: Chronon até 2025, Audace a partir de 2026).")
    st.write("- Os gaps são exibidos em deltas de tempo relativos à sessão.")
    st.write("- Linhas, cores, boxes e pontos representam pilotos individuais ou agrupamentos de dados.")

# Section for the Watch page
st.subheader("Página Watch")
st.info(
    "A página **Watch** fornece informações em tempo real sobre as sessões do final de semana e permite editar os horários das sessões diretamente pela página, sem acessar o código.\n"
    "- **Dia e Hora Atuais:** mostra a data e a hora atuais.\n"
    "- **Cronograma das Sessões:** horários de início e fim de cada sessão (editáveis).\n"
    "- **Tempo Decorrido e Tempo Restante:** acompanha há quanto tempo uma sessão está em andamento e quanto tempo falta.\n"
    "- **Informações da Próxima Sessão:** exibe a próxima sessão, sua duração e a contagem regressiva até o início."
)

st.markdown("""
### Visão Geral
A página Watch ajuda a manter você atualizado sobre o cronograma de corridas do final de semana. Você pode saber rapidamente:
- Qual sessão está em andamento no momento.
- Há quanto tempo ela está em andamento.
- Quando a próxima sessão vai começar.
- A duração total de cada sessão.
- Contagens regressivas para as próximas sessões.
- Editar os horários das sessões diretamente pela página.
""")

# Section for the MoTeC Graphs page
st.subheader("Página MoTeC Graphs")
st.info(
    "A página **MoTeC Graphs** permite gerar gráficos de dispersão a partir de dados do MoTeC.\n"
    "- Primeiro, gere um relatório em Excel a partir do software MoTeC.\n"
    "- Modifique o arquivo Excel conforme necessário.\n"
    "- Abra o Excel modificado diretamente por esta página para criar as visualizações de dispersão."
)

st.markdown("""
### Visão Geral
Esta página é voltada para análise e visualização de dados avançada:
- Gera gráficos de dispersão para analisar dados e tendências volta a volta.
- Requer pré-processamento dos arquivos Excel antes de carregá-los.
- Ajuda a visualizar diferenças de desempenho entre pilotos, voltas e sessões.
""")

# Section for the season race pace view
st.subheader("Ritmo da Temporada")
st.info(
    "Em **Escolha a sessão › Ritmo da Temporada**, o ritmo de corrida é comparado ao longo do ano. Cada corrida é "
    "filtrada sozinha, com as mesmas regras da página Dados de Corrida, e o gap de cada piloto é medido em % para a "
    "melhor média daquela corrida, o que deixa pistas diferentes comparáveis.\n"
    "- **Pilotos:** ranking pelo gap mediano, mapa corrida a corrida e constância.\n"
    "- **Companheiros de equipe:** quem teve o ritmo melhor e quem chegou na frente.\n"
    "- **Fabricantes:** os dois melhores colocados de cada marca, como no BoP da página de corrida.\n"
    "- **Queda de ritmo no stint:** quem perde mais tempo que o pelotão com o passar das voltas.\n"
    "- **Posições ganhas** e **Ritmo × pontos:** usam o grid e o resultado oficiais e os pontos do campeonato."
)

# Section for the Championship View
st.subheader("Championship View")
st.info(
    "Em **Escolha a sessão › Championship View**, aparecem os campeonatos oficiais de montadoras, equipes e pilotos "
    "do ano escolhido: classificação, evolução prova a prova, pontos por prova e quem pontuou para cada marca.\n\n"
    "Os dados oficiais (grids, resultados e campeonatos) ficam em `Data/YXX/Official` (por exemplo, `Data/Y26/Official`)."
)

# Section on how the data is updated
st.subheader("Atualização dos dados")
st.info(
    "Os arquivos de volta a volta e os dados oficiais vêm da cronometragem (Audace). **Não é preciso montar os "
    "Excel à mão**: o script `tools/update_official_data.py` baixa o CSV \"Volta a Volta\" de cada sessão e grava "
    "os Excel nas pastas de sempre (`Races` e `Practice_And_Qualy`, com os `Q` e `Q1` combinados), além dos grids, "
    "resultados e campeonatos. Arquivos que já existem nunca são sobrescritos.\n\n"
    "**Automático:** o GitHub roda o script todo dia às 22:30 e, no sábado e no domingo, também às 14:30. Quando há "
    "dados novos, ele abre (ou atualiza) um pull request \"Dados novos da Audace\" com o resumo e as conferências. "
    "Basta conferir e fazer o merge. Para rodar na hora: aba **Actions › Atualizar dados da Audace › Run workflow**.\n\n"
    "**Manual:**\n"
    "1. `pip install pandas openpyxl pdfplumber`\n"
    "2. `python tools/update_official_data.py`\n"
    "3. Faça commit das pastas novas em `Data/YXX` (`Y26` para 2026, `Y27` para 2027...).\n\n"
    "**Temporada nova:** o script usa a temporada mais recente listada na página inicial da Audace, então 2027 entra "
    "sem mudar nada. Nomes, equipes e marcas vêm dos documentos oficiais e as cores de destaque são as da temporada "
    "anterior; para ajustar (nomes como o app usa, troca de equipe no meio do ano, cores), acrescente a temporada em "
    "`SEASONS`, no `sc_shared.py`. Para atualizar uma temporada anterior: `python tools/update_official_data.py "
    "--year 2026 --skip-laps`."
)
