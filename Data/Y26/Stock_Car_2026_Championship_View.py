# Stock_Car_2026_Championship_View.py
# Championship View: official drivers', teams' and manufacturers' championships of a season,
# read from the official standings (Data/YXX/Official, see tools/update_official_data.py).
# Same code for every season: show(year).

import re
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import sc_official as O
import sc_season as S
from sc_shared import make_highlighters

DATA_DIR = Path(__file__).resolve().parent.parent
TAG_ORDER = {'Bonus': 0, 'R1': 1, 'ES': 1, 'R2': 2, 'End.': 2}
CMAP_PTS = 'Greens'
TEAM_COLORS = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#6a4ce2']
TIMING = {'crono.audacetech.com.br': 'Audace', 'www.chronon.com.br': 'Chronon', 'chronon.com.br': 'Chronon'}


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------
def _source_hosts(official: dict) -> list[str]:
    src = official.get('sources', pd.DataFrame())
    if src.empty or 'URL' not in src.columns:
        return []
    return sorted({urlparse(u).netloc for u in src['URL'].dropna()} - {''})


def _venues(base_dir: Path) -> dict:
    out = {}
    root = base_dir / 'Excel_Files' / 'Races'
    for d in root.iterdir() if root.exists() else []:
        m = re.match(r'ET(\d+)_(.+)', d.name)
        if m:
            out[int(m.group(1))] = m.group(2).replace('_', ' ')
    return out


def _event_key(e: str):
    m = re.match(r'ET(\d+) (.+)', e)
    return (int(m.group(1)), TAG_ORDER.get(m.group(2), 3)) if m else (99, 9)


def _hl(styler, cols_map: dict, year: int):
    hd, ht, hm = make_highlighters(year)
    for col, kind in cols_map.items():
        if col in styler.data.columns:
            styler = styler.apply({'driver': hd, 'team': ht, 'make': hm}[kind], subset=[col])
    return styler


def _rows_height(n, max_rows=34):
    return int(38 + 35 * min(max(n, 1), max_rows))


def _layout(fig, height, x_title='', y_title=''):
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=30, b=10),
                      legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='left', x=0, title=None),
                      hoverlabel=dict(namelength=-1), hovermode='x unified')
    fig.update_xaxes(title=x_title, showgrid=False)
    fig.update_yaxes(title=y_title, showgrid=True, gridcolor='rgba(128,128,128,0.15)', zeroline=False)
    return fig


# ---------------------------------------------------------------------------
# Shared pieces
# ---------------------------------------------------------------------------
def cumulative_chart(ev: pd.DataFrame, names: list, color_of, events: list, venue_of, label: str,
                     mode: str = 'Pontos acumulados'):
    """Running total of the points that count (discarded results left out), event by event,
    or each one's gap to the leader after every event."""
    counted = ev[~ev['Discarded']]
    pts = counted.pivot_table(index='Name', columns='Event', values='Points', aggfunc='sum').reindex(
        index=names, columns=events).fillna(0)
    cum = pts.cumsum(axis=1)
    gap_mode = mode != 'Pontos acumulados'
    y = cum - cum.max(axis=0) if gap_mode else cum
    fig = go.Figure()
    for n in names:
        fig.add_trace(go.Scatter(
            x=events, y=y.loc[n].values, mode='lines+markers', name=n,
            line=dict(color=color_of(n), width=2), marker=dict(size=6, color=color_of(n)),
            customdata=np.stack([pts.loc[n].values, cum.loc[n].values], axis=1),
            hovertemplate=(n + ': %{y:.0f} (total %{customdata[1]:.0f}, +%{customdata[0]:.0f} na prova)<extra></extra>'
                           if gap_mode else n + ': %{y:.0f} (+%{customdata[0]:.0f})<extra></extra>'),
        ))
    # end labels pushed apart so they never overlap
    ends = sorted(((float(y.loc[n].values[-1]), n) for n in names), reverse=True)
    span = float(np.nanmax(y.values) - np.nanmin(y.values)) or 1.0
    step = span * 0.055
    placed = []
    for v, n in ends:
        pos = v if not placed else min(v, placed[-1] - step)
        placed.append(pos)
        fig.add_annotation(x=events[-1], y=pos, text=f'{n} {cum.loc[n].values[-1]:.0f}', showarrow=False,
                           xanchor='left', xshift=10, font=dict(size=11, color=color_of(n)))
    fig.update_xaxes(categoryorder='array', categoryarray=events)
    fig = _layout(fig, 440, y_title='Diferença para o líder (pontos)' if gap_mode else label)
    fig.update_layout(margin=dict(r=190), showlegend=False)
    if gap_mode:
        fig.add_hline(y=0, line_color='gray', line_width=1)
    return fig


def chart_mode(key: str) -> str:
    return st.radio('Mostrar', ['Pontos acumulados', 'Diferença para o líder'], horizontal=True, key=key,
                    label_visibility='collapsed')


def heat(ev: pd.DataFrame, names: list, events: list, show_raw: bool = False, index_name: str = ''):
    num = ev.pivot_table(index='Name', columns='Event', values='Points', aggfunc='sum').reindex(index=names, columns=events)
    best = num.eq(num.max(axis=0), axis=1) & num.gt(0)
    text = None
    muted = None
    if show_raw:
        race = ev[ev['Type'] == 'race']
        text = race.pivot_table(index='Name', columns='Event', values='Raw', aggfunc='first').reindex(index=names, columns=events)
        pole = ev[ev['Type'] == 'pole'].pivot_table(index='Name', columns='Event', values='Points', aggfunc='sum').reindex(
            index=names, columns=events)
        text = text.where(pole.isna(), text.fillna('') + ' +P')
        muted = race.pivot_table(index='Name', columns='Event', values='Discarded', aggfunc='max').reindex(
            index=names, columns=events).fillna(False).astype(bool)
    vmax = float(np.nanmax(num.values)) if np.isfinite(num.values).any() else 1
    num.index.name = index_name
    return S.heat_styler(num, '{:.0f}', CMAP_PTS, 0, vmax, outline=best, text=text, muted=muted)


def standings_table(t: pd.DataFrame, year: int, hl: dict, height=None, fmt: dict | None = None):
    cfg = {'Pontos': st.column_config.ProgressColumn('Pontos', format='%d', min_value=0,
                                                     max_value=int(t['Pontos'].max() or 1))}
    sty = _hl(t.style.format(fmt or {}), hl, year)
    st.dataframe(sty, hide_index=True, use_container_width=True, column_config=cfg,
                 height=height or _rows_height(len(t)))


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
def show(year: int = 2026):
    st.image('header.png')
    st.title(f'Championship View — {year}')

    base_dir = DATA_DIR / f'Y{year % 100}'
    official = O.load_official(base_dir)
    if not official or official['champ'].empty or official['totals'].empty:
        st.info(f'Os campeonatos oficiais de {year} ainda não estão no app. Eles entram com a atualização automática '
                '(GitHub Actions → "Atualizar dados da Audace") ou rodando `python tools/update_official_data.py`.')
        return
    ch, tot, res = official['champ'], official['totals'], official['results']
    hosts = _source_hosts(official)
    timing = ' e '.join(dict.fromkeys(TIMING.get(h, h) for h in hosts)) or 'cronometragem oficial'
    venues = _venues(base_dir)
    finished = year < date.today().year

    def venue_of(e: str) -> str:
        m = re.match(r'ET(\d+)', e)
        return venues.get(int(m.group(1)), '') if m else ''

    names_by_car = O.driver_names(official, year)
    ch = ch.copy()
    tot = tot.copy()
    for df in (ch, tot):
        is_drv = df['Championship'] == 'drivers'
        df.loc[is_drv, 'Name'] = df.loc[is_drv, 'Car_ID'].map(lambda c: names_by_car.get(int(c)) if pd.notna(c) else None)
        is_team = df['Championship'] == 'teams'
        df.loc[is_team, 'Name'] = df.loc[is_team, 'Name'].map(O.nice_name)
        if 'Team' in df.columns:
            df['Team'] = df['Team'].map(O.nice_name)
    ch['Discarded'] = ch['Discarded'].astype(bool)
    # 2026 on: the pole points have their own column (they count for race 1); 2025: already inside race 1
    sep_pole = bool((ch['Type'] == 'pole').any())
    pole_note = ('A pole vale 2 pontos, que contam na corrida 1 da etapa.' if sep_pole else
                 'A tabela oficial desta temporada não separa os pontos da pole: eles já estão somados na corrida 1.')
    plus_p = ' "+P": mais os 2 pontos da pole, que contam na corrida 1.' if sep_pole else ''

    race_ev = ch[ch['Type'] == 'race']
    events = sorted(race_ev['Event'].unique(), key=_event_key)
    last_round = max(_event_key(e)[0] for e in events)
    res = res.copy()
    res['Driver'] = res['Car_ID'].map(names_by_car)

    st.caption(
        f'Campeonatos oficiais da Stock Car Pro Series {year} até a **{last_round}ª etapa** ({venues.get(last_round, "")}), '
        f'lidos das tabelas publicadas pela cronometragem ({timing}).'
        + ('' if finished else ' As tabelas de pilotos e equipes trazem a marca "resultado extraoficial" até a homologação.')
    )

    def leader_line(kind: str, what: str) -> str:
        t = tot[tot['Championship'] == kind].sort_values('Pos')
        if len(t) < 2:
            return ''
        a, b = t.iloc[0], t.iloc[1]
        verb = f'fechou o campeonato de {what} em 1º' if finished else f'lidera o campeonato de {what}'
        return (f"**{a['Name']}** {verb} com **{a['Total']:.0f}** pontos, "
                f"**{a['Total'] - b['Total']:.0f}** à frente de **{b['Name']}**.")

    st.markdown('  \n'.join(x for x in [leader_line('drivers', 'pilotos'), leader_line('makes', 'montadoras'),
                                        leader_line('teams', 'equipes')] if x))

    # races that the official table leaves (almost) without points
    num = race_ev[(race_ev['Championship'] == 'drivers') & race_ev['Raw'].astype(str).str.fullmatch(r'\d+')]
    zero = num.groupby('Event')['Points'].apply(lambda p: (p == 0).mean())
    no_pts = [e for e in events if zero.get(e, 0) >= 0.9]
    if no_pts:
        st.caption(f"⚠️ Na tabela oficial, {', '.join(no_pts)} aparece{'m' if len(no_pts) > 1 else ''} praticamente "
                   'sem pontos para ninguém; os números abaixo seguem a tabela oficial.')

    tabs = st.tabs(['🏭 Montadoras', '👥 Equipes', '🏁 Pilotos'])

    full = res[res['Race Tag'].isin(O.FULL_RACES) & res['Status'].notna()]  # races already run

    # ===========================================================================
    with tabs[0]:
    # ===========================================================================
        mk_ev = race_ev[race_ev['Championship'] == 'makes']
        mk_tot = tot[tot['Championship'] == 'makes'].sort_values('Pos')
        makes = mk_tot['Name'].tolist()
        per_ev = mk_ev.pivot_table(index='Event', columns='Name', values='Points', aggfunc='sum')
        top_make = per_ev.eq(per_ev.max(axis=1), axis=0)
        t = pd.DataFrame({
            'Pos': mk_tot['Pos'].values, 'Marca': makes, 'Pontos': mk_tot['Total'].values,
        })
        t['Diferença'] = (t['Pontos'].iloc[0] - t['Pontos']).map(lambda v: '—' if v == 0 else f'{v:.0f}')
        t['Melhor marca em'] = t['Marca'].map(lambda m: int(top_make[m].sum()) if m in top_make else 0)
        t['Vitórias'] = t['Marca'].map(lambda m: int(((full['Make'] == m) & (full['Finish'] == 1)).sum()))
        t['Pódios'] = t['Marca'].map(lambda m: int(((full['Make'] == m) & (full['Finish'] <= 3)).sum()))
        t['Carros por corrida'] = t['Marca'].map(
            lambda m: round(full[full['Make'] == m].groupby('Race').size().mean(), 1))
        st.subheader('Classificação')
        st.caption(f'Pontos oficiais do ranking de marcas: em cada prova, a marca soma os pontos de corrida dos seus **dois '
                   f'carros mais bem colocados**{" (sem os pontos de pole)" if sep_pole else ""}. "Melhor marca em" conta as provas ({len(per_ev)}) '
                   'em que ela somou mais. Vitórias e pódios são resultados dos pilotos nas provas completas.')
        standings_table(t, year, {'Marca': 'make'}, fmt={'Carros por corrida': '{:.1f}'})

        st.subheader('Evolução, prova a prova')
        mode = chart_mode(f'cv_mk_mode_{year}')
        st.plotly_chart(cumulative_chart(mk_ev, makes, lambda m: S.MAKE_COLORS.get(m, '#8c8c8c'), events, venue_of,
                                         'Pontos acumulados', mode), use_container_width=True)

        st.subheader('Pontos por marca e prova')
        st.caption('Mais escuro = mais pontos. Negrito com contorno: a marca que mais pontuou na prova.')
        st.dataframe(heat(mk_ev, makes, events, index_name='Marca'), use_container_width=True)

        # Who scored for each make: the two best cars of the make in each race
        pole_ev = ch[(ch['Championship'] == 'drivers') & (ch['Type'] == 'pole')]
        drv_ev = race_ev[race_ev['Championship'] == 'drivers'].merge(
            res[['Race', 'Car_ID', 'Make']].rename(columns={'Race': 'Event', 'Make': 'Race Make'}),
            on=['Event', 'Car_ID'], how='left')
        drv_ev['Race Make'] = drv_ev['Race Make'].fillna(drv_ev['Make'])
        top2 = (drv_ev.sort_values('Points', ascending=False).groupby(['Event', 'Race Make']).head(2))
        contrib = (top2.groupby(['Race Make', 'Name'])['Points'].agg(['sum', 'count']).reset_index()
                   .rename(columns={'Race Make': 'Marca', 'Name': 'Piloto', 'sum': 'Pontos', 'count': 'Provas'}))
        st.subheader('Quem pontuou para cada marca')
        st.caption('Pontos que cada piloto levou para a marca nas provas em que foi um dos dois melhores carros dela.')
        fig = go.Figure()
        for m in reversed(makes):
            c = contrib[contrib['Marca'] == m].sort_values('Pontos', ascending=False)
            for i, (_, r) in enumerate(c.iterrows()):
                fig.add_trace(go.Bar(
                    y=[m], x=[r['Pontos']], orientation='h', showlegend=False,
                    marker=dict(color=S.MAKE_COLORS.get(m, '#8c8c8c'), opacity=max(0.3, 1 - i * 0.12),
                                line=dict(color='white', width=2)),
                    text=r['Piloto'] if r['Pontos'] > 160 else '', textposition='inside', insidetextanchor='middle',
                    hovertemplate=f"<b>{r['Piloto']}</b><br>{m}: {r['Pontos']:.0f} pts em {r['Provas']} provas<extra></extra>",
                ))
        fig.update_layout(barmode='stack', bargap=0.35, uniformtext=dict(minsize=10, mode='hide'))
        fig = _layout(fig, 300, x_title='Pontos')
        fig.update_layout(hovermode='closest')
        st.plotly_chart(fig, use_container_width=True)

        st.subheader('Detalhe de uma prova')
        ev_sel = st.selectbox('Prova', events, index=len(events) - 1, format_func=lambda e: f'{e} · {venue_of(e)}',
                              key=f'cv_mk_ev_{year}')
        rows = []
        for m in makes:
            cars = top2[(top2['Event'] == ev_sel) & (top2['Race Make'] == m)].sort_values('Points', ascending=False)
            off = mk_ev[(mk_ev['Event'] == ev_sel) & (mk_ev['Name'] == m)]['Points']
            rows.append({
                'Marca': m, 'Pontos (oficial)': int(off.iat[0]) if len(off) else None,
                '1º carro': cars['Name'].iat[0] if len(cars) > 0 else '—', 'Pts 1º': int(cars['Points'].iat[0]) if len(cars) > 0 else 0,
                '2º carro': cars['Name'].iat[1] if len(cars) > 1 else '—', 'Pts 2º': int(cars['Points'].iat[1]) if len(cars) > 1 else 0,
                'Carros': int(((res['Race'] == ev_sel) & (res['Make'] == m)).sum()),
            })
        d = pd.DataFrame(rows).sort_values('Pontos (oficial)', ascending=False)
        st.dataframe(_hl(d.style, {'Marca': 'make'}, year), hide_index=True, use_container_width=True)
        diff = d[d['Pontos (oficial)'] != d['Pts 1º'] + d['Pts 2º']]
        if not diff.empty:
            msgs = []
            for _, r in diff.iterrows():
                gap = r['Pontos (oficial)'] - (r['Pts 1º'] + r['Pts 2º'])
                p = pole_ev[(pole_ev['Event'] == ev_sel) & (pole_ev['Make'] == r['Marca'])]
                why = (f" — a diferença é a pole de {p['Name'].iat[0]} ({r['Marca']}), que a tabela de marcas só somou nesta etapa"
                       if len(p) and gap == p['Points'].iat[0] else '')
                msgs.append(f"{r['Marca']}: {r['Pontos (oficial)']} na tabela oficial, {r['Pts 1º'] + r['Pts 2º']} pelos dois "
                            f"melhores carros{why}")
            st.caption('⚠️ Nesta prova a tabela oficial de marcas não bate com a soma dos dois melhores carros. ' + '; '.join(msgs) + '.')

    # ===========================================================================
    with tabs[1]:
    # ===========================================================================
        tm_ev = ch[ch['Championship'] == 'teams']
        tm_race = tm_ev  # race points + pole points (which count for race 1)
        tm_tot = tot[tot['Championship'] == 'teams'].sort_values('Pos')
        teams = tm_tot['Name'].tolist()
        per_ev = tm_race.pivot_table(index='Event', columns='Name', values='Points', aggfunc='sum')
        top_team = per_ev.eq(per_ev.max(axis=1), axis=0)
        pole_pts = tm_ev[tm_ev['Type'] == 'pole'].groupby('Name')['Points'].sum()
        t = pd.DataFrame({'Pos': tm_tot['Pos'].values, 'Equipe': teams, 'Marca': tm_tot['Make'].values,
                          'Pontos': tm_tot['Total'].values})
        t['Diferença'] = (t['Pontos'].iloc[0] - t['Pontos']).map(lambda v: '—' if v == 0 else f'{v:.0f}')
        t['Descartes'] = tm_tot['Discards'].values
        if sep_pole:
            t['Pontos de pole'] = t['Equipe'].map(pole_pts).fillna(0).astype(int)
        t['Melhor equipe em'] = t['Equipe'].map(lambda m: int(top_team[m].sum()) if m in top_team else 0)
        st.subheader('Classificação')
        st.caption(f'Pontos oficiais do campeonato de equipes, já sem os resultados descartados. {pole_note} '
                   '"Melhor equipe em" conta as provas em que a equipe somou mais pontos.')
        standings_table(t, year, {'Equipe': 'team', 'Marca': 'make'})

        n_lines = 6
        st.subheader(f'Evolução das {n_lines} primeiras')
        top_teams = teams[:n_lines]
        mode = chart_mode(f'cv_tm_mode_{year}')
        st.plotly_chart(cumulative_chart(tm_race[tm_race['Name'].isin(top_teams)], top_teams,
                                         lambda n: TEAM_COLORS[top_teams.index(n) % len(TEAM_COLORS)], events, venue_of,
                                         'Pontos acumulados (sem descartes)', mode), use_container_width=True)
        st.caption('As linhas somam só os resultados que contam hoje (sem os descartados), com os pontos de pole na '
                   'corrida 1; o fim de cada linha é o total oficial.')

        st.subheader('Pontos por equipe e prova')
        st.caption('Mais escuro = mais pontos. Negrito com contorno: a equipe que mais pontuou na prova. '
                   'Em cinza: resultado descartado na tabela oficial.' + plus_p)
        st.dataframe(heat(tm_race, teams, events, show_raw=True, index_name='Equipe'), use_container_width=True,
                     height=_rows_height(len(teams)))

    # ===========================================================================
    with tabs[2]:
    # ===========================================================================
        dr_ev = ch[ch['Championship'] == 'drivers']
        dr_race = dr_ev  # race points + pole points (which count for race 1)
        dr_tot = tot[tot['Championship'] == 'drivers'].sort_values('Pos')
        drivers = dr_tot['Name'].tolist()
        poles = dr_ev[dr_ev['Type'] == 'pole'].groupby('Name').size()
        fin = full.dropna(subset=['Finish'])
        t = pd.DataFrame({'Pos': dr_tot['Pos'].values, 'Nº': dr_tot['Car_ID'].astype(int).values, 'Piloto': drivers,
                          'Equipe': dr_tot['Team'].values, 'Marca': dr_tot['Make'].values, 'Pontos': dr_tot['Total'].values})
        t['Diferença'] = (t['Pontos'].iloc[0] - t['Pontos']).map(lambda v: '—' if v == 0 else f'{v:.0f}')
        t['Descartes'] = dr_tot['Discards'].values
        if sep_pole:
            t['Poles'] = t['Piloto'].map(poles).fillna(0).astype(int)
        t['Vitórias'] = t['Nº'].map(lambda c: int(((fin['Car_ID'] == c) & (fin['Finish'] == 1)).sum()))
        t['Pódios'] = t['Nº'].map(lambda c: int(((fin['Car_ID'] == c) & (fin['Finish'] <= 3)).sum()))
        t['Melhor resultado'] = t['Nº'].map(lambda c: (f"P{int(fin[fin['Car_ID'] == c]['Finish'].min())}"
                                                      if (fin['Car_ID'] == c).any() else '—'))
        st.subheader('Classificação')
        st.caption(f'Pontos oficiais do campeonato de pilotos, já sem os descartes. {pole_note} Vitórias, pódios e '
                   'melhor resultado contam as provas completas (sem o segmento de 20 voltas do endurance).')
        standings_table(t, year, {'Piloto': 'driver', 'Equipe': 'team', 'Marca': 'make'})

        n_lines = 6
        st.subheader(f'Evolução dos {n_lines} primeiros')
        top_drv = drivers[:n_lines]
        mode = chart_mode(f'cv_dr_mode_{year}')
        st.plotly_chart(cumulative_chart(dr_race[dr_race['Name'].isin(top_drv)], top_drv,
                                         lambda n: TEAM_COLORS[top_drv.index(n) % len(TEAM_COLORS)], events, venue_of,
                                         'Pontos acumulados (sem descartes)', mode), use_container_width=True)
        st.caption('As linhas somam só os resultados que contam hoje: os descartados (em cinza na tabela abaixo) ficam '
                   'de fora, e os pontos de pole entram na corrida 1; o fim de cada linha é o total oficial.')

        st.subheader('Pontos por piloto e prova')
        st.caption('NC = não classificado, NP = não participou, DSC = desclassificado, EXC = excluído. Negrito com '
                   'contorno: quem mais pontuou na prova. Em cinza: resultado descartado.' + plus_p)
        st.dataframe(heat(dr_race, drivers, events, show_raw=True, index_name='Piloto'), use_container_width=True,
                     height=_rows_height(len(drivers)))

    with st.expander('De onde vêm os números'):
        st.markdown(
            '- Tabelas oficiais de campeonato (pilotos, equipes e ranking de marcas), grids e resultados oficiais de '
            f"cada prova, publicados em {', '.join(hosts) or 'site da cronometragem'}.\n"
            '- Durante a temporada, a atualização automática (GitHub Actions) baixa os PDFs depois de cada etapa e '
            f'reescreve os arquivos em `Data/Y{year % 100}/Official`; à mão: `pip install pdfplumber` e '
            '`python tools/update_official_data.py`.\n'
            '- A conferência feita na extração: em cada linha das três tabelas, a soma dos pontos que contam mais o '
            'pole dá o total impresso, e a soma dos descartados dá a coluna "Dsc".'
        )
        src = official.get('sources', pd.DataFrame())
        if not src.empty:
            st.dataframe(src, hide_index=True, use_container_width=True)
