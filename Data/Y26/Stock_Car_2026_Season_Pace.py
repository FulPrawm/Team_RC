# Stock_Car_2026_Season_Pace.py
# Season-wide race pace ("Season Pace"): every race is filtered on its own, with the
# same rules as the race-data page, and drivers, teammates and manufacturers are
# compared across the season.

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from pathlib import Path

import sc_season as S
import sc_official as O
from sc_shared import get_season, make_highlighters

CMAP = 'RdYlGn_r'
FILTRO_PADRAO = 3.0


# ---------------------------------------------------------------------------
# Cached loading / computing
# ---------------------------------------------------------------------------
def _dir_signature(base_dir: Path) -> tuple:
    root = base_dir / 'Excel_Files' / 'Races'
    if not root.exists():
        return ()
    sig = []
    for f in sorted(root.rglob('*.xlsx')):
        try:
            stt = f.stat()
            sig.append((str(f.relative_to(base_dir)), stt.st_mtime_ns, stt.st_size))
        except OSError:
            continue
    return tuple(sig)


@st.cache_data(show_spinner=False)
def _load(base_dir: Path, signature: tuple, year: int) -> pd.DataFrame:
    return S.load_race_laps(base_dir, year)


@st.cache_data(show_spinner=False)
def _compute(base_dir: Path, signature: tuple, year: int, race_sel: tuple,
             pct_s: float, pct_d: float, half: bool, min_laps: int) -> dict:
    laps = _load(base_dir, signature, year)
    laps = laps[laps['Race'].isin(race_sel)]
    races = S.races_table(laps)
    kept = S.filter_laps(laps, pct_s, pct_d, half, min_laps)
    finish = S.finishing_order(laps)
    dr = S.driver_race_pace(kept, races)
    mk = S.make_race_pace(kept, finish, races)
    pdrop = S.pace_drop(laps)
    return dict(races=races, dr=dr, finish=finish, mk=mk, pdrop=pdrop, n_laps=len(kept))


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _fmt(v, nd=2, suffix=''):
    return '—' if v is None or pd.isna(v) else f'{v:.{nd}f}{suffix}'


def _style_hl(styler, cols_map: dict, year: int):
    hd, ht, hm = make_highlighters(year)
    for col, kind in cols_map.items():
        if col in styler.data.columns:
            styler = styler.apply({'driver': hd, 'team': ht, 'make': hm}[kind], subset=[col])
    return styler


def _heat(pv: pd.DataFrame, nd: int, vmin: float | None = 0, vmax: float | None = None):
    """Race-by-race table colored by value; 0 (the best of the race) in bold with a border, empty cells '—'."""
    return S.heat_styler(pv, '{:.%df}' % nd, CMAP, vmin, vmax, outline_zero=True)


def _rows_height(n: int, max_rows: int = 32) -> int:
    return int(38 + 35 * min(max(n, 1), max_rows))


def _base_layout(fig: go.Figure, height: int, x_title: str = '', y_title: str = '') -> go.Figure:
    fig.update_layout(
        height=height, margin=dict(l=10, r=10, t=30, b=10),
        legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='left', x=0, title=None),
        hoverlabel=dict(namelength=-1),
    )
    fig.update_xaxes(title=x_title, showgrid=True, gridcolor='rgba(128,128,128,0.15)', zeroline=False)
    fig.update_yaxes(title=y_title, showgrid=True, gridcolor='rgba(128,128,128,0.15)', zeroline=False)
    return fig


def _tick_color() -> str:
    """Median/mean ticks: white on the dark theme (the default here), black on the light one."""
    try:
        return 'black' if st.context.theme.type == 'light' else 'white'
    except Exception:
        return 'white'


def _strip_chart(df: pd.DataFrame, cat: str, val: str, order: list, hover_race: str,
                 x_title: str, x_max: float | None = None, x_min: float | None = None,
                 color_by: str | None = 'Manufacturer', ref_zero: bool = False) -> go.Figure:
    """One dot per race for each row of `order`, the median as a solid tick and the mean as a dashed one."""
    fig = go.Figure()
    d = df[df[cat].isin(order)].copy()
    lo = x_min if x_min is not None else d[val].min()
    hi = x_max if x_max is not None else d[val].max()
    d['x'] = d[val].clip(lower=lo, upper=hi)
    d['out'] = (d[val] > hi) | (d[val] < lo)
    # numeric rows (first of `order` on top), so the ticks can span the row height
    pos = {name: len(order) - 1 - i for i, name in enumerate(order)}
    d['y'] = d[cat].map(pos)
    if color_by:
        groups = [(m, d[d[color_by] == m]) for m in S.MAKE_ORDER] + [('Outros', d[~d[color_by].isin(S.MAKE_ORDER)])]
    else:
        groups = [('Corridas', d)]
    for name, g in groups:
        if g.empty:
            continue
        color = S.MAKE_COLORS.get(name, '#8c8c8c')
        for out_flag, sym in [(False, 'circle'), (True, 'circle-open')]:
            gg = g[g['out'] == out_flag]
            if gg.empty:
                continue
            fig.add_trace(go.Scatter(
                x=gg['x'], y=gg['y'], mode='markers', name=name,
                legendgroup=name, showlegend=not out_flag,
                marker=dict(size=9, color=color, symbol=sym, opacity=0.75,
                            line=dict(width=1.5 if out_flag else 1, color=color if out_flag else 'white')),
                customdata=np.stack([gg[cat], gg[hover_race], gg[val]], axis=1),
                hovertemplate='<b>%{customdata[0]}</b><br>%{customdata[1]}: %{customdata[2]:.2f}<extra></extra>',
            ))
    stats = d.groupby(cat)[val].agg(['median', 'mean']).reindex(order).dropna(how='all')
    ys = stats.index.map(pos).to_numpy(dtype=float)
    tick = _tick_color()
    med_x = stats['median'].clip(lower=lo, upper=hi).to_numpy()
    fig.add_trace(go.Scatter(
        x=np.column_stack([med_x, med_x, np.full_like(med_x, np.nan)]).ravel(),
        y=np.column_stack([ys - 0.38, ys + 0.38, np.full_like(ys, np.nan)]).ravel(),
        mode='lines', name='Mediana', line=dict(color=tick, width=3), hoverinfo='skip',
    ))
    # one trace per row, so every dashed tick starts its dash pattern at the top
    for i, (x, y) in enumerate(zip(stats['mean'].clip(lower=lo, upper=hi), ys)):
        fig.add_trace(go.Scatter(
            x=[x, x], y=[y - 0.38, y + 0.38], mode='lines', name='Média', legendgroup='Média',
            showlegend=i == 0, line=dict(color=tick, width=2.5, dash='5px,3px'), hoverinfo='skip',
        ))
    # hover on the ticks: invisible point at the median of each row
    fig.add_trace(go.Scatter(
        x=stats['median'].clip(lower=lo, upper=hi), y=ys, mode='markers', showlegend=False,
        marker=dict(size=14, color='rgba(0,0,0,0)'),
        customdata=np.stack([stats.index, stats['median'], stats['mean']], axis=1),
        hovertemplate='<b>%{customdata[0]}</b><br>Mediana: %{customdata[1]:.2f}<br>'
                      'Média: %{customdata[2]:.2f}<extra></extra>',
    ))
    if ref_zero:
        fig.add_vline(x=0, line_dash='dash', line_color='gray', line_width=1)
    fig.update_yaxes(tickmode='array', tickvals=list(pos.values()), ticktext=list(pos.keys()),
                     range=[-0.6, len(order) - 0.4])
    return _base_layout(fig, height=max(320, 26 * len(order) + 90), x_title=x_title)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def show(year: int = 2026):
    st.image('header.png')
    st.title(f'Ritmo da Temporada — {year}')
    st.caption(
        'Ritmo de corrida ao longo do ano. Cada corrida é filtrada sozinha, com as mesmas regras da página '
        '**Dados de Corrida**: a volta 1 fica de fora, só contam os carros que fizeram pelo menos metade das '
        'voltas, e só entram as voltas próximas da mais rápida da corrida e da mais rápida do próprio piloto.'
    )

    season = get_season(year)
    BASE_DIR = Path(__file__).resolve().parent.parent / season.folder
    sig = _dir_signature(BASE_DIR)

    with st.spinner('Carregando todas as corridas da temporada…'):
        laps_all = _load(BASE_DIR, sig, year)
    if laps_all.empty:
        st.error('Nenhuma corrida encontrada para esta temporada.')
        return
    all_races = S.races_table(laps_all)
    race_names = all_races['Race'].tolist()
    race_venue = dict(zip(all_races['Race'], all_races['Venue']))

    # -----------------------------------------------------------------------
    # Filters (same controls as the other pages)
    # -----------------------------------------------------------------------
    st.subheader('🔵 Filtro')
    col_c1, col_c2 = st.columns(2)
    with col_c1:
        filtro_10_5 = st.checkbox('Usar 10% (sessão) e 5% (piloto)', value=False, key='sp_105')
    with col_c2:
        metade = st.checkbox('Considerar apenas 50% das voltas filtradas de cada piloto (as mais rápidas)',
                             value=False, key='sp_half')
    col_f1, col_f2 = st.columns(2)
    with col_f1:
        pct_s = st.slider('Volta mais rápida da corrida (%)', 0.0, 20.0,
                          10.0 if filtro_10_5 else FILTRO_PADRAO, 0.5, disabled=filtro_10_5, key='sp_ps')
    with col_f2:
        pct_d = st.slider('Volta mais rápida de cada piloto (%)', 0.0, 20.0,
                          5.0 if filtro_10_5 else FILTRO_PADRAO, 0.5, disabled=filtro_10_5, key='sp_pd')

    c1, c2, c3 = st.columns([3, 1.2, 1.2])
    with c1:
        sel = st.multiselect('Corridas (vazio = todas):', race_names, default=[],
                             format_func=lambda r: f'{r} · {race_venue[r]}', placeholder='Todas', key='sp_races')
    race_sel = tuple(sel) if sel else tuple(race_names)
    with c2:
        min_laps = st.selectbox('Voltas dentro do filtro', [1, 3, 5, 10], index=0,
                                format_func=lambda v: 'Qualquer' if v == 1 else f'{v} ou mais', key='sp_minlaps')
    with c3:
        min_races = st.number_input('Mínimo de corridas no ranking', min_value=1, max_value=len(race_sel),
                                    value=S.default_min_races(len(race_sel)), step=1, key='sp_minraces')

    with st.spinner('Calculando…'):
        R = _compute(BASE_DIR, sig, year, race_sel, pct_s, pct_d, metade, int(min_laps))
    races, dr, finish, mk, pdrop = R['races'], R['dr'], R['finish'], R['mk'], R['pdrop']
    if dr.empty:
        st.warning('Nenhuma volta sobrou com esse filtro.')
        return
    race_order = races['Race'].tolist()

    sd = S.season_drivers(dr, int(min_races))
    sm = S.season_makes(mk)
    st.caption(
        f"**{R['n_laps']:,} voltas** dentro do filtro · **{len(races)} corridas** · "
        f"**{dr['Driver'].nunique()} pilotos**. Ranking com pilotos em pelo menos **{int(min_races)}** corridas."
    )

    # Lead sentence
    if not sd.empty and not sm.empty:
        top = sd.iloc[0]
        mtop = sm.iloc[0]
        st.markdown(
            f"**{top['Driver']}** teve o melhor ritmo mediano da temporada, **{_fmt(top['Median'])}%** atrás "
            f"do melhor ritmo médio de cada corrida. Entre as marcas, os dois melhores colocados da "
            f"**{mtop['Manufacturer']}** ficaram em média **{_fmt(mtop['Mean_s'], 3)} s** por volta da marca mais "
            f"rápida, e foram a mais rápida em **{int(mtop['Quickest'])}** de **{int(mtop['Races'])}** corridas."
        )

    tabs = st.tabs(['🏁 Pilotos', '🤝 Companheiros de equipe', '🏭 Fabricantes', '📉 Queda de ritmo no stint',
                    '🔄 Posições ganhas', '🏆 Ritmo × pontos'])

    # =======================================================================
    with tabs[0]:
    # =======================================================================
        st.subheader('Ranking da temporada por ritmo de corrida')
        st.caption(
            'Para cada corrida: a média das voltas do piloto dentro do filtro, em % atrás da melhor média daquela '
            'corrida (0% = o mais rápido). O ranking usa a **mediana** das corridas de cada piloto, que não é '
            'distorcida por uma corrida ruim. "Mais rápido em" conta as corridas em que ele teve a melhor média.'
        )
        if sd.empty:
            st.info('Nenhum piloto com o mínimo de corridas escolhido.')
        else:
            t = sd.rename(columns={
                'Driver': 'Piloto', 'Team': 'Equipe', 'Manufacturer': 'Marca', 'Races': 'Corridas',
                'Median': 'Gap mediano (%)', 'Mean': 'Gap médio (%)', 'Fastest': 'Mais rápido em',
                'Top5': 'Top 5 em', 'Best Race': 'Melhor corrida', 'Best Gap': 'Gap nela (%)',
            })[['#', 'Piloto', 'Equipe', 'Marca', 'Corridas', 'Gap mediano (%)', 'Gap médio (%)',
                'Mais rápido em', 'Top 5 em', 'Melhor corrida', 'Gap nela (%)']]
            sty = (t.style.format({'Gap mediano (%)': '{:.2f}', 'Gap médio (%)': '{:.2f}', 'Gap nela (%)': '{:.2f}'})
                   .background_gradient(cmap=CMAP, subset=['Gap mediano (%)', 'Gap médio (%)']))
            sty = _style_hl(sty, {'Piloto': 'driver', 'Equipe': 'team', 'Marca': 'make'}, year)
            st.dataframe(sty, hide_index=True, use_container_width=True, height=_rows_height(len(t)))

            st.subheader('Corrida a corrida')
            st.caption('Gap de cada piloto para a melhor média da corrida, em %. Em negrito: o mais rápido da '
                       'corrida. "—" = não contou (abandono, menos da metade das voltas ou não correu).')
            pv = (dr[dr['Driver'].isin(sd['Driver'])]
                  .pivot_table(index='Driver', columns='Race', values='Gap (%)', aggfunc='first')
                  .reindex(index=sd['Driver'], columns=[r for r in race_order]))
            pv.index.name = 'Piloto'
            vmax = float(np.nanpercentile(pv.values, 95)) if np.isfinite(pv.values).any() else 1.0
            st.dataframe(_heat(pv, 2, 0, vmax), use_container_width=True, height=_rows_height(len(pv)))

            st.subheader('Constância ao longo do ano')
            n_top = min(30, len(sd))
            st.caption(
                f'Os {n_top} pilotos com o melhor gap mediano: um ponto por corrida, colorido pela marca, e a '
                'mediana como traço contínuo e a média como traço tracejado. Pontos mais espalhados = temporada '
                'menos constante; a média longe da mediana indica corridas fora da curva. Pontos vazados '
                'ficaram além da borda do gráfico.'
            )
            order = sd['Driver'].head(n_top).tolist()
            x_max = max(1.0, float(np.ceil(np.nanpercentile(dr[dr['Driver'].isin(order)]['Gap (%)'], 95) * 2) / 2))
            fig = _strip_chart(dr.assign(RaceLabel=dr['Race'] + ' · ' + dr['Venue']), 'Driver', 'Gap (%)', order,
                               'RaceLabel', 'Gap para a melhor média da corrida (%)', x_max=x_max, x_min=0)
            st.plotly_chart(fig, use_container_width=True)

    # =======================================================================
    with tabs[1]:
    # =======================================================================
        st.subheader('Duelos entre companheiros de equipe')
        st.caption(
            'Companheiros na mesma corrida, para duplas com pelo menos 3 corridas de ritmo juntos. O **Piloto A** é '
            'quem teve a média mais rápida mais vezes. O gap é A contra B (negativo = A mais rápido). "À frente na '
            'bandeirada" usa a ordem de cruzamento da cronometragem, antes de punições.'
        )
        duels = S.teammate_duels(dr, finish)
        if duels.empty:
            st.info('Nenhuma dupla com corridas suficientes.')
        else:
            t = pd.DataFrame({
                'Equipe': duels['Equipe'],
                'Piloto A': duels['Piloto A'],
                'Piloto B': duels['Piloto B'],
                'Ritmo (A–B)': duels['A mais rápido'].astype(str) + '–' + duels['B mais rápido'].astype(str),
                'Gap mediano A−B (%)': duels['Gap mediano A−B (%)'],
                'Bandeirada (A–B)': duels['A à frente na bandeirada'].astype(str) + '–'
                                    + duels['B à frente na bandeirada'].astype(str),
                'Corridas': duels['Corridas'],
            })
            sty = t.style.format({'Gap mediano A−B (%)': '{:+.2f}'})
            sty = _style_hl(sty, {'Equipe': 'team', 'Piloto A': 'driver', 'Piloto B': 'driver'}, year)
            st.dataframe(sty, hide_index=True, use_container_width=True, height=_rows_height(len(t)))
            st.caption('Ritmo (A–B): em quantas corridas cada um teve a média mais rápida. '
                       'Bandeirada (A–B): quantas vezes cada um cruzou a linha na frente do outro.')

    # =======================================================================
    with tabs[2]:
    # =======================================================================
        st.subheader('Fabricantes: os dois melhores colocados de cada marca')
        st.caption(
            'Como na tabela de BoP da página de corrida: em cada corrida, os dois carros de cada marca que '
            'cruzaram a linha mais à frente, e a média das voltas deles dentro do filtro. O gap é para a marca '
            'mais rápida daquela corrida.'
        )
        if mk.empty:
            st.info('Sem dados de fabricantes.')
        else:
            t = sm.rename(columns={'Manufacturer': 'Marca', 'Races': 'Corridas', 'Mean_s': 'Gap médio (s)',
                                   'Median_s': 'Gap mediano (s)', 'Mean_pct': 'Gap médio (%)',
                                   'Quickest': 'Mais rápida em'})
            sty = t.style.format({'Gap médio (s)': '{:.3f}', 'Gap mediano (s)': '{:.3f}', 'Gap médio (%)': '{:.2f}'})
            sty = _style_hl(sty, {'Marca': 'make'}, year)
            st.dataframe(sty, hide_index=True, use_container_width=True)

            st.markdown('##### Gap para a marca mais rápida, corrida a corrida')
            fig = go.Figure()
            for m in S.MAKE_ORDER:
                g = mk[mk['Manufacturer'] == m]
                if g.empty:
                    continue
                col = S.MAKE_COLORS[m]
                fig.add_trace(go.Scatter(
                    x=g['Race'], y=g['Gap (s)'], mode='lines+markers', name=m,
                    line=dict(color=col, width=2),
                    marker=dict(size=[13 if q else 8 for q in g['Quickest']], color=col,
                                line=dict(width=[2.5 if q else 1 for q in g['Quickest']],
                                          color=['black' if q else 'white' for q in g['Quickest']])),
                    customdata=np.stack([g['Venue'], g['Gap (%)'], g['Cars']], axis=1),
                    hovertemplate=('<b>' + m + '</b> · %{x} %{customdata[0]}<br>%{y:.3f} s (%{customdata[1]:.2f}%)'
                                   '<br>%{customdata[2]}<extra></extra>'),
                ))
            fig.update_xaxes(categoryorder='array', categoryarray=race_order)
            st.plotly_chart(_base_layout(fig, 380, y_title='Gap para a marca mais rápida (s/volta)'),
                            use_container_width=True)
            st.caption('Pontos maiores com contorno preto: corridas em que a marca foi a mais rápida.')

            pv = mk.pivot_table(index='Manufacturer', columns='Race', values='Gap (s)', aggfunc='first')
            pv = pv.reindex(index=[m for m in sm['Manufacturer']], columns=race_order)
            pv.index.name = 'Marca'
            st.dataframe(_heat(pv, 3), use_container_width=True)

            det = st.selectbox('Detalhe de uma corrida:', race_order, index=len(race_order) - 1,
                               format_func=lambda r: f'{r} · {race_venue.get(r, "")}', key='sp_mk_det')
            d = mk[mk['Race'] == det][['Manufacturer', 'Cars', 'Laps', 'Avg', 'Gap (s)', 'Gap (%)']].rename(columns={
                'Manufacturer': 'Marca', 'Cars': 'Carros (posição na bandeirada)', 'Laps': 'Voltas',
                'Avg': 'Média (s)'})
            sty = d.style.format({'Média (s)': '{:.3f}', 'Gap (s)': '{:.3f}', 'Gap (%)': '{:.2f}'})
            st.dataframe(_style_hl(sty, {'Marca': 'make'}, year), hide_index=True, use_container_width=True)

    # =======================================================================
    with tabs[3]:
    # =======================================================================
        st.subheader('Quem perde mais tempo ao longo do stint')
        per_make, s_make = S.pace_drop_by(pdrop, 'Manufacturer')
        if s_make.empty:
            st.info('Sem voltas suficientes para medir a queda de ritmo.')
        else:
            worst = s_make.sort_values('Median', ascending=False).iloc[0]
            best = s_make.iloc[0]
            st.markdown(
                f"Os carros da **{worst['Manufacturer']}** perderam mais tempo que o pelotão ao longo do "
                f"stint em **{int(worst['Worse'])}** de **{int(worst['Races'])}** corridas, "
                f"**{_fmt(worst['Median'], 3)} s** a cada 10 voltas na mediana. "
                f"A **{best['Manufacturer']}** foi a que melhor segurou o ritmo ({_fmt(best['Median'], 3)} s a cada 10 voltas)."
            )
            st.caption(
                'Para cada carro: a inclinação do tempo de volta contra o número da volta dentro de cada stint '
                '(o stint é cortado na volta do pit, então pneu novo e reabastecimento não contam como ganho), '
                'usando as voltas dentro do filtro 10%/5% e pelo menos 10 voltas. O valor é comparado com o carro '
                'mediano da mesma corrida, em segundos a cada 10 voltas: **positivo = ficou mais lento que o '
                'pelotão** com o passar das voltas (por exemplo, desgaste de pneu). Pista, combustível e safety car '
                'afetam todos, então se cancelam. Um ponto por corrida; o traço contínuo é a mediana da temporada e o '
                'tracejado, a média. '
                'Esta análise usa sempre o filtro 10%/5%, independentemente do filtro acima.'
            )
            pm = per_make.merge(races[['Race', 'Venue']], on='Race', how='left')
            pm['RaceLabel'] = pm['Race'] + ' · ' + pm['Venue'] + ' (' + pm['Cars'].astype(str) + ' carros)'
            lim = float(np.nanmax(np.abs(pm['Rel']))) if len(pm) else 1.0
            fig = _strip_chart(pm, 'Manufacturer', 'Rel', s_make['Manufacturer'].tolist(), 'RaceLabel',
                               'Perda em relação ao pelotão (s a cada 10 voltas)', x_min=-lim, x_max=lim,
                               ref_zero=True)
            st.plotly_chart(fig, use_container_width=True)

            mr = max(3, S.default_min_races(len(races)) // 2)
            for key, label, kind in [('Team', 'Equipe', 'team'), ('Driver', 'Piloto', 'driver')]:
                _, s_k = S.pace_drop_by(pdrop, key, min_races=mr)
                st.markdown(f'##### Por {label.lower()} (mín. {mr} corridas)')
                t = s_k.rename(columns={key: label, 'Races': 'Corridas', 'Median': 'Mediana (s/10v)',
                                        'Mean': 'Média (s/10v)', 'Worse': 'Corridas pior que o pelotão'})
                sty = (t.style.format({'Mediana (s/10v)': '{:+.3f}', 'Média (s/10v)': '{:+.3f}'})
                       .background_gradient(cmap=CMAP, subset=['Mediana (s/10v)']))
                st.dataframe(_style_hl(sty, {label: kind}, year), hide_index=True, use_container_width=True,
                             height=_rows_height(len(t), 20))

    # =======================================================================
    with tabs[4]:
    # =======================================================================
        _positions_tab(year, BASE_DIR, races, laps_all[laps_all['Race'].isin(race_sel)], int(min_races))

    # =======================================================================
    with tabs[5]:
    # =======================================================================
        _points_tab(year, BASE_DIR, races, sd, mk)

    with st.expander('Como os números são calculados'):
        st.markdown(
            '- **Voltas:** arquivos de cada corrida em `Excel_Files/Races`. Cada corrida é filtrada sozinha, com '
            'as mesmas regras da página Dados de Corrida (volta 1 fora; só carros com pelo menos metade das voltas '
            'do carro com mais voltas; voltas dentro de X% da mais rápida da corrida e de Y% da mais rápida do '
            'próprio piloto). A opção "voltas dentro do filtro" tira da corrida o piloto com menos voltas válidas.\n'
            '- **Gap (%):** média do piloto menos a melhor média da corrida, dividido pela melhor média. Usar % '
            'deixa pistas de tamanhos diferentes comparáveis.\n'
            '- **Fabricantes:** os dois carros de cada marca que cruzaram a linha mais à frente (pela '
            'cronometragem, antes de punições) e a média de todas as voltas deles dentro do filtro.\n'
            '- **Equipes:** pilotos que trocaram de equipe contam para a equipe em que correram em cada etapa.\n'
            '- **Queda de ritmo:** a volta do pit é a que ficou mais de 15% acima da mediana do pelotão naquela '
            'mesma volta; o stint é cortado ali. Stints com menos de 5 voltas não entram.\n'
            '- Carros convidados que não estão no dicionário da temporada aparecem pelo número (ex.: #54).'
        )


# ---------------------------------------------------------------------------
# Tabs that use the official documents (grid, results, points)
# ---------------------------------------------------------------------------
def _positions_tab(year: int, base_dir: Path, races: pd.DataFrame, laps: pd.DataFrame, min_races: int):
    st.subheader('Posições ganhas e perdidas')
    official = O.load_official(base_dir)
    if not official:
        st.info('Esta análise usa o **Grid PDF** (com as punições pré-corrida) e o **resultado oficial** de cada '
                f'prova. Os dados oficiais desta temporada ainda não estão em `{O.official_dir(base_dir).relative_to(base_dir.parent.parent)}`.')
        return
    O.show_positions(official, laps, races, year, min_races)


def _points_tab(year: int, base_dir: Path, races: pd.DataFrame, sd: pd.DataFrame, mk: pd.DataFrame):
    st.subheader('Ritmo × pontos')
    official = O.load_official(base_dir)
    if not official or official['champ'].empty:
        st.info('Esta análise usa os pontos oficiais do campeonato. Os dados oficiais desta temporada ainda não '
                'estão disponíveis.')
        return
    O.show_pace_vs_points(official, races, sd, mk, year)
