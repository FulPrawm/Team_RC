# sc_official.py
# Official documents of each race (starting grid, classification) and the official
# championship tables, extracted from the timing provider's PDFs into
# Data/YXX/Official/*.csv by tools/update_official_data.py.

import re
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import sc_season as S
from sc_shared import get_season, make_highlighters

CMAP = 'RdYlGn_r'
CMAP_GAIN = 'RdYlGn'          # positions gained: green = gained, red = lost
FULL_RACES = ('R1', 'R2', 'End')  # the 20-lap endurance segment (ES) is not a full race
LAP1_COLOR, REST_COLOR = '#6a4ce2', '#f2a600'


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------
def official_dir(base_dir: Path) -> Path:
    return base_dir / 'Official'


def _signature(base_dir: Path) -> tuple:
    d = official_dir(base_dir)
    return tuple((f.name, f.stat().st_mtime_ns) for f in sorted(d.glob('*.csv'))) if d.exists() else ()


@st.cache_data(show_spinner=False)
def _read(base_dir: Path, sig: tuple) -> dict:
    d = official_dir(base_dir)
    out = {}
    for key, fn in [('results', 'results.csv'), ('champ', 'championship.csv'),
                    ('totals', 'championship_totals.csv'), ('notes', 'race_notes.csv'), ('sources', 'sources.csv')]:
        f = d / fn
        out[key] = pd.read_csv(f) if f.exists() else pd.DataFrame()
    return out


def load_official(base_dir: Path) -> dict:
    """{'results', 'champ', 'totals', 'notes', 'sources'}; empty dict if the data is not there yet."""
    if not (official_dir(base_dir) / 'results.csv').exists():
        return {}
    return _read(base_dir, _signature(base_dir))


def nice_name(s) -> str:
    """'EUROFARMA RC' -> 'Eurofarma RC', 'AMATTHEIS/TMG' -> 'Amattheis/TMG'."""
    if not isinstance(s, str):
        return s
    def word(w):
        if len(w) <= 3 or re.search(r'\d', w):
            return w.upper()
        return '-'.join('/'.join(p.capitalize() if len(p) > 3 else p.upper() for p in part.split('/'))
                        for part in w.split('-'))
    return ' '.join(word(w) for w in s.split())


def driver_names(official: dict, year: int) -> dict:
    """Car number -> driver name as used in the rest of the app (falls back to the official spelling)."""
    season = get_season(year)
    names = {}
    tot = official.get('totals', pd.DataFrame())
    if not tot.empty:
        d = tot[tot['Championship'] == 'drivers'].dropna(subset=['Car_ID'])
        names.update({int(c): nice_name(n) for c, n in zip(d['Car_ID'], d['Name'])})
    res = official.get('results', pd.DataFrame())
    if not res.empty:
        for c, n in zip(res['Car_ID'], res['Grid Name']):
            if int(c) not in names and isinstance(n, str):
                names[int(c)] = nice_name(n.split(' / ')[0])
    names.update(season.drivers)
    return names


def _style_hl(styler, cols_map: dict, year: int):
    hd, ht, hm = make_highlighters(year)
    for col, kind in cols_map.items():
        if col in styler.data.columns:
            styler = styler.apply({'driver': hd, 'team': ht, 'make': hm}[kind], subset=[col])
    return styler


def _rows_height(n: int, max_rows: int = 32) -> int:
    return int(38 + 35 * min(max(n, 1), max_rows))


def _layout(fig, height, x_title='', y_title=''):
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=30, b=10),
                      legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='left', x=0, title=None),
                      hoverlabel=dict(namelength=-1))
    fig.update_xaxes(title=x_title, showgrid=True, gridcolor='rgba(128,128,128,0.15)', zeroline=False)
    fig.update_yaxes(title=y_title, showgrid=True, gridcolor='rgba(128,128,128,0.15)', zeroline=False)
    return fig


# ---------------------------------------------------------------------------
# Positions gained
# ---------------------------------------------------------------------------
def positions(official: dict, laps: pd.DataFrame, year: int) -> pd.DataFrame:
    """One row per classified car per full race: grid, place after lap 1, official finish."""
    res = official['results']
    res = res[res['Race Tag'].isin(FULL_RACES) & (res['Status'] == 'Classificado')].dropna(subset=['Grid', 'Finish'])
    res = res.copy()
    # Place at the end of lap 1, from the crossing times of the timing
    lap1 = laps[laps['Lap'] == 1].dropna(subset=['Crossing Seconds']).copy()
    lap1['Lap 1'] = lap1.groupby('Race')['Crossing Seconds'].rank(method='first')
    res = res.merge(lap1[['Race', 'Car_ID', 'Lap 1']], on=['Race', 'Car_ID'], how='left')
    season = get_season(year)
    names = driver_names(official, year)
    res['Driver'] = res['Car_ID'].map(names)
    res['Team'] = [_team_at(season, car, rnd) for car, rnd in zip(res['Car_ID'], res['Round'])]
    res['Gained'] = res['Grid'] - res['Finish']
    res['Gained Lap 1'] = res['Grid'] - res['Lap 1']
    res['Gained Rest'] = res['Lap 1'] - res['Finish']
    return res


def _team_at(season, car, rnd):
    for first, last, team in season.team_changes.get(int(car), []):
        if first <= rnd <= last:
            return team
    return season.teams.get(int(car))


def show_positions(official: dict, laps: pd.DataFrame, races: pd.DataFrame, year: int, min_races: int):
    pos = positions(official, laps, year)
    pos = pos[pos['Race'].isin(races['Race'])]
    if pos.empty:
        st.info('Nenhuma corrida com grid e resultado oficiais nas corridas escolhidas.')
        return
    race_order = [r for r in races['Race'] if r in set(pos['Race'])]
    st.caption(
        'Posição de largada do **Grid PDF oficial** (já com as punições pré-corrida) contra a posição final do '
        '**resultado oficial** (com as punições pós-corrida). Só contam os carros classificados. A largada é a ordem '
        'entre os carros alinhados no grid (a casa 1 costuma ficar vazia na Stock Car). O ganho é dividido em '
        '**volta 1** (largada até o fim da primeira volta, pela cronometragem) e **resto da corrida** (inclui '
        'pit stop e punições depois da bandeirada).'
    )
    g = pos.groupby('Driver')
    sd = pd.DataFrame({
        'Corridas': g['Race'].nunique(),
        'Largada média': g['Grid'].mean(),
        'Chegada média': g['Finish'].mean(),
        'Ganho médio': g['Gained'].mean(),
        'Na volta 1': g['Gained Lap 1'].mean(),
        'No resto': g['Gained Rest'].mean(),
        'Total ganho': g['Gained'].sum(),
    })
    best = pos.loc[pos.groupby('Driver')['Gained'].idxmax(), ['Driver', 'Race', 'Gained']].set_index('Driver')
    sd['Melhor corrida'] = best['Race'] + ' (' + best['Gained'].map(lambda v: f'{v:+.0f}') + ')'
    sd = sd.join(pos.sort_values('Round').groupby('Driver')[['Team']].last())
    sd = sd[sd['Corridas'] >= min_races].sort_values('Ganho médio', ascending=False).reset_index()
    sd.insert(0, '#', np.arange(1, len(sd) + 1))

    if not sd.empty:
        top, low = sd.iloc[0], sd.iloc[-1]
        st.markdown(
            f"**{top['Driver']}** foi quem mais ganhou posições: **{top['Ganho médio']:+.1f}** por corrida em média "
            f"(**{top['Na volta 1']:+.1f}** na volta 1). **{low['Driver']}** foi quem mais perdeu "
            f"(**{low['Ganho médio']:+.1f}** por corrida)."
        )

    st.markdown('##### Média de posições ganhas por corrida')
    fig = go.Figure()
    d = sd.sort_values('Ganho médio')
    fig.add_trace(go.Bar(y=d['Driver'], x=d['Na volta 1'], orientation='h', name='Volta 1',
                         marker=dict(color=LAP1_COLOR), hovertemplate='%{y}<br>Volta 1: %{x:+.2f}<extra></extra>'))
    fig.add_trace(go.Bar(y=d['Driver'], x=d['No resto'], orientation='h', name='Resto da corrida',
                         marker=dict(color=REST_COLOR), hovertemplate='%{y}<br>Resto: %{x:+.2f}<extra></extra>'))
    fig.add_trace(go.Scatter(y=d['Driver'], x=d['Ganho médio'], mode='markers', name='Total',
                             marker=dict(symbol='line-ns', size=16, line=dict(width=3, color='black')),
                             hovertemplate='%{y}<br>Total: %{x:+.2f}<extra></extra>'))
    fig.update_layout(barmode='relative', bargap=0.35)
    fig.add_vline(x=0, line_color='gray', line_width=1)
    st.plotly_chart(_layout(fig, max(360, 24 * len(d) + 90), x_title='Posições por corrida (+ ganhou, − perdeu)'),
                    use_container_width=True)

    t = sd[['#', 'Driver', 'Team', 'Corridas', 'Largada média', 'Chegada média', 'Ganho médio', 'Na volta 1',
            'No resto', 'Total ganho', 'Melhor corrida']].rename(columns={'Driver': 'Piloto', 'Team': 'Equipe'})
    fmt = {c: '{:+.2f}' for c in ['Ganho médio', 'Na volta 1', 'No resto']}
    fmt.update({'Largada média': '{:.1f}', 'Chegada média': '{:.1f}', 'Total ganho': '{:+.0f}'})
    lim = float(sd['Ganho médio'].abs().max() or 1)
    sty = t.style.format(fmt).background_gradient(cmap=CMAP_GAIN, subset=['Ganho médio'], vmin=-lim, vmax=lim)
    st.dataframe(_style_hl(sty, {'Piloto': 'driver', 'Equipe': 'team'}, year), hide_index=True,
                 use_container_width=True, height=_rows_height(len(t)))

    st.markdown('##### Corrida a corrida')
    st.caption('Posições ganhas (+) ou perdidas (−) entre o grid e o resultado oficial. "—" = não classificado ou não correu.')
    pv = (pos[pos['Driver'].isin(sd['Driver'])].pivot_table(index='Driver', columns='Race', values='Gained', aggfunc='first')
          .reindex(index=sd['Driver'], columns=race_order))
    pv.index.name = 'Piloto'
    lim = float(np.nanpercentile(np.abs(pv.values), 95)) if np.isfinite(pv.values).any() else 1
    st.dataframe(S.heat_styler(pv, '{:+.0f}', CMAP_GAIN, -lim, lim), use_container_width=True,
                 height=_rows_height(len(pv)))

    st.caption('Em média, os carros classificados ganham posições porque quem abandona à frente sai da conta.')
    for key, label in [('Make', 'Marca'), ('Team', 'Equipe')]:
        st.markdown(f'##### Por {label.lower()}')
        gg = pos.dropna(subset=[key]).groupby(key)
        t = pd.DataFrame({'Carros-corrida': gg.size(), 'Largada média': gg['Grid'].mean(),
                          'Chegada média': gg['Finish'].mean(), 'Ganho médio': gg['Gained'].mean(),
                          'Na volta 1': gg['Gained Lap 1'].mean(), 'No resto': gg['Gained Rest'].mean()})
        t = t.sort_values('Ganho médio', ascending=False).reset_index().rename(columns={key: label})
        lim = float(t['Ganho médio'].abs().max() or 1)
        sty = t.style.format({'Largada média': '{:.1f}', 'Chegada média': '{:.1f}',
                              **{c: '{:+.2f}' for c in ['Ganho médio', 'Na volta 1', 'No resto']}}) \
            .background_gradient(cmap=CMAP_GAIN, subset=['Ganho médio'], vmin=-lim, vmax=lim)
        st.dataframe(_style_hl(sty, {label: 'team' if key == 'Team' else 'make'}, year), hide_index=True,
                     use_container_width=True, height=_rows_height(len(t), 20))

    notes = official.get('notes', pd.DataFrame())
    if not notes.empty:
        n = notes[notes['Race'].isin(race_order)].copy()
        if not n.empty:
            n['Documento'] = n['Document'].map({'grid': 'Grid', 'result': 'Resultado'})
            with st.expander(f'Punições e avisos oficiais impressos no grid e no resultado ({len(n)})'):
                st.dataframe(n[['Race', 'Documento', 'Note']].rename(columns={'Race': 'Corrida', 'Note': 'Aviso'}),
                             hide_index=True, use_container_width=True)


# ---------------------------------------------------------------------------
# Pace against points
# ---------------------------------------------------------------------------
def points_per_race(official: dict, races: pd.DataFrame, year: int) -> pd.DataFrame:
    """Official drivers' points per race started, in the races with lap data (pole points count for race 1)."""
    ch, res = official['champ'], official['results']
    drv = ch[(ch['Championship'] == 'drivers') & ch['Type'].isin(['race', 'pole']) & ch['Event'].isin(races['Race'])]
    drv = drv.groupby(['Event', 'Car_ID'], as_index=False)['Points'].sum()
    started = res[res['Race'].isin(races['Race']) & res['Status'].notna() & (res['Status'] != 'Não largou')][['Race', 'Car_ID']]
    started = started.assign(Started=True)
    d = drv.merge(started, left_on=['Event', 'Car_ID'], right_on=['Race', 'Car_ID'], how='inner')
    names = driver_names(official, year)
    d['Driver'] = d['Car_ID'].map(names)
    g = d.groupby('Driver')
    return pd.DataFrame({'Races started': g.size(), 'Points': g['Points'].sum(),
                         'Points per race': g['Points'].mean()}).reset_index()


def show_pace_vs_points(official: dict, races: pd.DataFrame, sd: pd.DataFrame, mk: pd.DataFrame, year: int):
    if sd.empty:
        st.info('Nenhum piloto no ranking de ritmo com o filtro atual.')
        return
    ppr = points_per_race(official, races, year)
    d = sd[['Driver', 'Team', 'Manufacturer', 'Median', 'Races']].merge(ppr, on='Driver', how='inner')
    if len(d) < 3:
        st.info('Pilotos insuficientes para comparar ritmo e pontos.')
        return
    b, a = np.polyfit(d['Median'], d['Points per race'], 1)
    pred = a + b * d['Median']
    d['Acima do esperado'] = d['Points per race'] - pred
    r2 = 1 - ((d['Points per race'] - pred) ** 2).sum() / ((d['Points per race'] - d['Points per race'].mean()) ** 2).sum()
    over = d.sort_values('Acima do esperado', ascending=False).iloc[0]
    under = d.sort_values('Acima do esperado').iloc[0]
    st.markdown(
        f"Cada **0,1%** a mais de gap de ritmo custou em média **{abs(b) * 0.1:.1f} pontos por corrida**, e o "
        f"ritmo sozinho explica **{r2 * 100:.0f}%** da diferença de pontos entre os **{len(d)}** pilotos. "
        f"**{over['Driver']}** fez **{over['Acima do esperado']:+.1f}** pontos por corrida acima do que o ritmo dele "
        f"indicaria; **{under['Driver']}** ficou **{under['Acima do esperado']:+.1f}** abaixo."
    )
    st.caption(
        'Um ponto por piloto do ranking de ritmo (aba Pilotos). Pontos = pontos oficiais do campeonato de pilotos '
        'por corrida largada, nas corridas com dados de volta (com os pontos de pole na corrida 1, antes dos descartes). Acima da linha '
        'tracejada = mais pontos do que o ritmo indicaria: largadas, estratégia, sorte ou menos punições.'
    )
    fig = go.Figure()
    for m in S.MAKE_ORDER + ['Outros']:
        g = d[d['Manufacturer'] == m] if m != 'Outros' else d[~d['Manufacturer'].isin(S.MAKE_ORDER)]
        if g.empty:
            continue
        fig.add_trace(go.Scatter(
            x=g['Median'], y=g['Points per race'], mode='markers', name=m,
            marker=dict(size=10, color=S.MAKE_COLORS.get(m, '#8c8c8c'), line=dict(width=1, color='white')),
            customdata=np.stack([g['Driver'], g['Acima do esperado'], g['Races started']], axis=1),
            hovertemplate=('<b>%{customdata[0]}</b><br>Gap mediano: %{x:.2f}%<br>%{y:.1f} pts/corrida '
                           '(%{customdata[2]} corridas)<br>vs. esperado: %{customdata[1]:+.1f}<extra></extra>'),
        ))
    xs = np.linspace(d['Median'].min(), d['Median'].max(), 20)
    fig.add_trace(go.Scatter(x=xs, y=a + b * xs, mode='lines', name='Esperado pelo ritmo',
                             line=dict(color='gray', dash='dash', width=2), hoverinfo='skip'))
    lab = pd.concat([d.nsmallest(1, 'Median'), d.nlargest(2, 'Acima do esperado'),
                     d.nsmallest(2, 'Acima do esperado')]).drop_duplicates('Driver')
    for _, r in lab.iterrows():
        above = r['Acima do esperado'] >= 0
        fig.add_annotation(x=r['Median'], y=r['Points per race'], text=r['Driver'], showarrow=True, arrowhead=0,
                           arrowwidth=1, arrowcolor='gray', ax=30 if above else -30, ay=-22 if above else 22,
                           font=dict(size=11))
    st.plotly_chart(_layout(fig, 460, x_title='Gap mediano para a melhor média de cada corrida (%)',
                            y_title='Pontos por corrida'), use_container_width=True)

    t = d.sort_values('Acima do esperado', ascending=False)[
        ['Driver', 'Team', 'Median', 'Races started', 'Points', 'Points per race', 'Acima do esperado']].rename(columns={
            'Driver': 'Piloto', 'Team': 'Equipe', 'Median': 'Gap mediano (%)', 'Races started': 'Corridas',
            'Points': 'Pontos', 'Points per race': 'Pontos/corrida', 'Acima do esperado': 'Acima do esperado (pts/corrida)'})
    sty = t.style.format({'Gap mediano (%)': '{:.2f}', 'Pontos/corrida': '{:.1f}',
                          'Acima do esperado (pts/corrida)': '{:+.1f}'}) \
        .background_gradient(cmap=CMAP_GAIN, subset=['Acima do esperado (pts/corrida)'],
                             vmin=-float(d['Acima do esperado'].abs().max()), vmax=float(d['Acima do esperado'].abs().max()))
    st.dataframe(_style_hl(sty, {'Piloto': 'driver', 'Equipe': 'team'}, year), hide_index=True,
                 use_container_width=True, height=_rows_height(len(t)))

    # Makes: pace of the two best finishers against official makes' points
    ch = official['champ']
    mpts = ch[(ch['Championship'] == 'makes') & ch['Event'].isin(races['Race'])]
    if not mpts.empty and not mk.empty:
        s = mk.groupby('Manufacturer')['Gap (s)'].mean().rename('Gap médio (s)')
        p = mpts.groupby('Name')['Points'].mean().rename('Pontos por corrida (oficial)')
        t = pd.concat([s, p], axis=1).dropna().sort_values('Gap médio (s)').reset_index().rename(columns={'index': 'Marca'})
        st.markdown('##### Marcas: ritmo × pontos')
        st.caption('Gap médio dos dois melhores colocados de cada marca para a marca mais rápida, e a média de pontos '
                   'por corrida no campeonato oficial de montadoras (que também soma os dois melhores carros).')
        sty = t.style.format({'Gap médio (s)': '{:.3f}', 'Pontos por corrida (oficial)': '{:.1f}'})
        st.dataframe(_style_hl(sty, {'Marca': 'make'}, year), hide_index=True, use_container_width=True)
