# sc_season.py
# Season-wide race-pace calculations (no Streamlit here, so they can be tested on their own).
#
# Every race is filtered on its own, exactly as in the race-data page
# (Stock_Car_2026_Race_Data.py): lap 1 is left out, only cars that ran at least
# half the laps of the car with the most laps count, and a lap is kept when it is
# within X % of the race's fastest lap and within Y % of the car's own fastest lap.

import math
import re
from pathlib import Path

import numpy as np
import pandas as pd

from sc_shared import enrich_session, convert_to_seconds, coerce_numeric_cols

# Manufacturer colors: three slots of a palette validated for color-blind readers.
MAKE_ORDER  = ['Chevrolet', 'Mitsubishi', 'Toyota']
MAKE_COLORS = {'Chevrolet': '#257de0', 'Mitsubishi': '#f47230', 'Toyota': '#00b894'}

SECTOR_COLS   = ['S1 Tm', 'S2 Tm', 'S3 Tm']
TEMPORAL_COLS = ['Lap Tm (S)', 'S1 Tm', 'S2 Tm', 'S3 Tm', 'SPT', 'Avg Speed']

# A lap this much slower than the field's median on the same lap is a pit lap
# (in practice the lap that crosses the pit lane, 1.25–3x the field median).
PIT_LAP_RATIO = 1.15


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------
def _race_meta(folder: str, stem: str) -> dict:
    m = re.search(r'ET(\d+)', folder, flags=re.IGNORECASE)
    rnd = int(m.group(1)) if m else 99
    venue = folder.split('_', 1)[1].replace('_', ' ') if '_' in folder else folder
    tag = re.sub(r'^ET\d+_', '', stem, flags=re.IGNORECASE)
    tag_order = int(re.search(r'(\d+)$', tag).group(1)) if re.search(r'(\d+)$', tag) else 1
    short = 'End.' if tag.lower().startswith('end') else tag.upper()
    return {
        'Round': rnd,
        'Round Folder': folder,
        'Venue': venue,
        'Race Tag': tag,
        'Race': f'ET{rnd:02d} {short}',
        'Race Order': rnd * 10 + tag_order,
        'Race File': stem,
    }


def race_files(base_dir: Path) -> list[tuple[str, Path]]:
    races_root = base_dir / 'Excel_Files' / 'Races'
    if not races_root.exists():
        return []
    out = []
    for d in sorted(p for p in races_root.iterdir() if p.is_dir()):
        for f in sorted(d.glob('*.xlsx')):
            out.append((d.name, f))
    return out


def load_race_laps(base_dir: Path, year: int) -> pd.DataFrame:
    """Every lap of every race of the season, with driver, team, make and race labels."""
    frames = []
    for folder, f in race_files(base_dir):
        df = pd.read_excel(f)
        df = enrich_session(df, folder, year)
        for col in SECTOR_COLS:
            if col in df.columns:
                df[col] = df[col].apply(convert_to_seconds)
        df = coerce_numeric_cols(df, TEMPORAL_COLS)
        if 'Crossing Time' in df.columns:
            df['Crossing Seconds'] = pd.to_timedelta(df['Crossing Time'], errors='coerce').dt.total_seconds()
        for k, v in _race_meta(folder, f.stem).items():
            df[k] = v
        frames.append(df)
    if not frames:
        return pd.DataFrame()
    laps = pd.concat(frames, ignore_index=True)
    # Guest cars missing from the season dictionaries keep their number as a name.
    laps['Driver'] = laps['Driver'].fillna('#' + laps['Car_ID'].astype(str))
    laps = laps.dropna(subset=['Lap Tm (S)'])
    return laps.sort_values(['Race Order', 'Car_ID', 'Lap']).reset_index(drop=True)


def races_table(laps: pd.DataFrame) -> pd.DataFrame:
    """One row per race, in calendar order."""
    cols = ['Race', 'Race Order', 'Round', 'Venue', 'Race Tag', 'Race File']
    return laps[cols].drop_duplicates('Race').sort_values('Race Order').reset_index(drop=True)


# ---------------------------------------------------------------------------
# Lap filter and finishing order (same rules as the race-data page)
# ---------------------------------------------------------------------------
def filter_laps(laps: pd.DataFrame, pct_session: float, pct_driver: float,
                half_fastest: bool = False, min_laps: int = 1) -> pd.DataFrame:
    """Laps that count for race pace, filtered race by race."""
    if laps.empty:
        return laps.copy()
    g_race = laps.groupby('Race')
    race_best = g_race['Lap Tm (S)'].transform('min')
    car_laps = laps.groupby(['Race', 'Car_ID'])['Lap'].transform('nunique')
    race_max_laps = car_laps.groupby(laps['Race']).transform('max')
    valid = car_laps >= np.floor(race_max_laps * 0.5)
    base = laps[valid & (laps['Lap'] > 1)].copy()

    drv_fast = base.groupby(['Race', 'Car_ID'])['Lap Tm (S)'].transform('min')
    limit_s = race_best.loc[base.index] * (1 + pct_session / 100)
    kept = base[(base['Lap Tm (S)'] <= limit_s) & (base['Lap Tm (S)'] <= drv_fast * (1 + pct_driver / 100))].copy()

    if half_fastest and not kept.empty:
        rk = kept.groupby(['Race', 'Car_ID'])['Lap Tm (S)'].rank(method='first')
        cnt = kept.groupby(['Race', 'Car_ID'])['Lap Tm (S)'].transform('count')
        kept = kept[rk <= (cnt + 1) // 2].copy()

    if min_laps > 1 and not kept.empty:
        cnt = kept.groupby(['Race', 'Car_ID'])['Lap Tm (S)'].transform('count')
        kept = kept[cnt >= min_laps].copy()
    return kept


def finishing_order(laps: pd.DataFrame) -> pd.DataFrame:
    """Order at the flag from the timing: most laps first, then earliest last crossing."""
    rows = []
    for race, df in laps.groupby('Race', sort=False):
        last = df.sort_values('Lap').groupby('Car_ID').tail(1)
        t = last[['Car_ID', 'Driver', 'Team', 'Manufacturer', 'Lap']].rename(columns={'Lap': 'Laps'})
        t['Last Crossing'] = last['Crossing Seconds'].values if 'Crossing Seconds' in last else np.nan
        t = t.sort_values(['Laps', 'Last Crossing'], ascending=[False, True], na_position='last')
        t['Finish'] = np.arange(1, len(t) + 1)
        t['Race'] = race
        rows.append(t)
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


# ---------------------------------------------------------------------------
# Drivers
# ---------------------------------------------------------------------------
def driver_race_pace(kept: pd.DataFrame, races: pd.DataFrame) -> pd.DataFrame:
    """One row per driver per race: average of kept laps and gap to the fastest average."""
    if kept.empty:
        return pd.DataFrame()
    g = kept.groupby(['Race', 'Car_ID'])
    out = g.agg(
        Driver=('Driver', 'first'), Team=('Team', 'first'), Manufacturer=('Manufacturer', 'first'),
        Laps=('Lap Tm (S)', 'count'), Avg=('Lap Tm (S)', 'mean'),
        Best=('Lap Tm (S)', 'min'), Std=('Lap Tm (S)', 'std'),
    ).reset_index()
    out['Fastest Avg'] = out.groupby('Race')['Avg'].transform('min')
    out['Gap (s)'] = out['Avg'] - out['Fastest Avg']
    out['Gap (%)'] = out['Gap (s)'] / out['Fastest Avg'] * 100
    out['Pace Rank'] = out.groupby('Race')['Avg'].rank(method='min').astype(int)
    out = out.merge(races[['Race', 'Race Order', 'Venue']], on='Race', how='left')
    return out.sort_values(['Race Order', 'Pace Rank']).reset_index(drop=True)


def latest(df: pd.DataFrame, key: str, cols: list[str]) -> pd.DataFrame:
    """Most recent value of `cols` for each `key` (drivers who changed team count for the latest one)."""
    return df.sort_values('Race Order').drop_duplicates(key, keep='last').set_index(key)[cols]


def season_drivers(dr: pd.DataFrame, min_races: int) -> pd.DataFrame:
    """Season ranking by the median of each driver's gap (%) to the fastest average of each race."""
    if dr.empty:
        return pd.DataFrame()
    agg = dr.groupby('Driver').agg(
        Races=('Race', 'nunique'),
        Median=('Gap (%)', 'median'),
        Mean=('Gap (%)', 'mean'),
        Fastest=('Pace Rank', lambda s: int((s == 1).sum())),
        Top5=('Pace Rank', lambda s: int((s <= 5).sum())),
    )
    best_idx = dr.groupby('Driver')['Gap (%)'].idxmin()
    best = dr.loc[best_idx, ['Driver', 'Race', 'Gap (%)']].set_index('Driver')
    agg['Best Race'] = best['Race']
    agg['Best Gap'] = best['Gap (%)']
    agg = agg.join(latest(dr, 'Driver', ['Team', 'Manufacturer']))
    agg = agg[agg['Races'] >= min_races].sort_values(['Median', 'Mean']).reset_index()
    agg.insert(0, '#', np.arange(1, len(agg) + 1))
    return agg


def teammate_duels(dr: pd.DataFrame, finish: pd.DataFrame, min_races: int = 3) -> pd.DataFrame:
    """Teammates (same team, same race) compared on race pace and on the order at the flag."""
    if dr.empty:
        return pd.DataFrame()
    pos = finish.set_index(['Race', 'Car_ID'])['Finish'] if not finish.empty else pd.Series(dtype=float)
    d = dr.dropna(subset=['Team']).copy()
    d['Finish'] = [pos.get((r, c), np.nan) for r, c in zip(d['Race'], d['Car_ID'])]
    pairs = {}
    for (race, team), g in d.groupby(['Race', 'Team']):
        rows = g.to_dict('records')
        for i in range(len(rows)):
            for j in range(i + 1, len(rows)):
                a, b = sorted([rows[i], rows[j]], key=lambda r: r['Driver'])
                key = (team, a['Driver'], b['Driver'])
                pairs.setdefault(key, []).append((a, b))
    out = []
    for (team, an, bn), lst in pairs.items():
        if len(lst) < min_races:
            continue
        a_faster = sum(a['Avg'] < b['Avg'] for a, b in lst)
        b_faster = sum(b['Avg'] < a['Avg'] for a, b in lst)
        # A is the driver who had the faster average more often
        swap = b_faster > a_faster
        if swap:
            an, bn, a_faster, b_faster = bn, an, b_faster, a_faster
            lst = [(b, a) for a, b in lst]
        gaps = [(a['Avg'] - b['Avg']) / min(a['Avg'], b['Avg']) * 100 for a, b in lst]
        a_ahead = sum(1 for a, b in lst if pd.notna(a['Finish']) and pd.notna(b['Finish']) and a['Finish'] < b['Finish'])
        b_ahead = sum(1 for a, b in lst if pd.notna(a['Finish']) and pd.notna(b['Finish']) and b['Finish'] < a['Finish'])
        out.append({
            'Equipe': team, 'Piloto A': an, 'A mais rápido': a_faster, 'B mais rápido': b_faster,
            'Piloto B': bn, 'Gap mediano A−B (%)': float(np.median(gaps)),
            'A à frente na bandeirada': a_ahead, 'B à frente na bandeirada': b_ahead, 'Corridas': len(lst),
        })
    if not out:
        return pd.DataFrame()
    res = pd.DataFrame(out)
    return res.sort_values(['Equipe', 'Corridas'], ascending=[True, False]).reset_index(drop=True)


# ---------------------------------------------------------------------------
# Manufacturers (two best finishers of each make, as in the race page's BoP table)
# ---------------------------------------------------------------------------
def make_race_pace(kept: pd.DataFrame, finish: pd.DataFrame, races: pd.DataFrame) -> pd.DataFrame:
    if kept.empty or finish.empty:
        return pd.DataFrame()
    top2 = (finish.dropna(subset=['Manufacturer'])
            .sort_values(['Race', 'Finish'])
            .groupby(['Race', 'Manufacturer']).head(2))
    rows = []
    for (race, make), t in top2.groupby(['Race', 'Manufacturer']):
        laps = kept[(kept['Race'] == race) & kept['Car_ID'].isin(t['Car_ID'])]
        if laps.empty:
            continue
        rows.append({
            'Race': race, 'Manufacturer': make, 'Avg': laps['Lap Tm (S)'].mean(), 'Laps': len(laps),
            'Cars': ', '.join(f"{d} (P{p})" for d, p in zip(t['Driver'], t['Finish'])),
        })
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    out['Best Make Avg'] = out.groupby('Race')['Avg'].transform('min')
    out['Gap (s)'] = out['Avg'] - out['Best Make Avg']
    out['Gap (%)'] = out['Gap (s)'] / out['Best Make Avg'] * 100
    out['Quickest'] = out['Gap (s)'] == 0
    out = out.merge(races[['Race', 'Race Order', 'Venue']], on='Race', how='left')
    return out.sort_values(['Race Order', 'Gap (s)']).reset_index(drop=True)


def season_makes(mk: pd.DataFrame) -> pd.DataFrame:
    if mk.empty:
        return pd.DataFrame()
    s = mk.groupby('Manufacturer').agg(
        Races=('Race', 'nunique'), Mean_s=('Gap (s)', 'mean'), Median_s=('Gap (s)', 'median'),
        Mean_pct=('Gap (%)', 'mean'), Quickest=('Quickest', 'sum'),
    ).sort_values('Mean_s').reset_index()
    s.insert(0, '#', np.arange(1, len(s) + 1))
    return s


# ---------------------------------------------------------------------------
# Pace drop over a stint ("who loses more time as the race goes on")
# ---------------------------------------------------------------------------
def pace_drop(laps: pd.DataFrame, min_stint_laps: int = 5, min_car_laps: int = 10) -> pd.DataFrame:
    """
    For each car and race: slope of lap time against lap number, within each stint,
    on laps inside the 10 % / 5 % filter, compared with the median car of the same
    race. Stints are split at pit laps, so the stop (fresh tyres, fuel) does not
    count as pace gained. Positive = the car got slower than the field did, in
    seconds per 10 laps. Track, fuel load and safety cars affect the whole field,
    so they cancel out.
    """
    if laps.empty:
        return pd.DataFrame()
    df = laps.copy()
    df['Field Median'] = df.groupby(['Race', 'Lap'])['Lap Tm (S)'].transform('median')
    df['Pit Lap'] = df['Lap Tm (S)'] > df['Field Median'] * PIT_LAP_RATIO
    df = df.sort_values(['Race', 'Car_ID', 'Lap'])
    df['Stint'] = df.groupby(['Race', 'Car_ID'])['Pit Lap'].cumsum()

    kept = filter_laps(df, 10.0, 5.0)
    kept = kept[~kept['Pit Lap']]
    rows = []
    for (race, car), g in kept.groupby(['Race', 'Car_ID']):
        slopes, weights = [], []
        for _, s in g.groupby('Stint'):
            if len(s) >= min_stint_laps and s['Lap'].nunique() > 1:
                slopes.append(np.polyfit(s['Lap'], s['Lap Tm (S)'], 1)[0])
                weights.append(len(s))
        if sum(weights) >= min_car_laps:
            rows.append({
                'Race': race, 'Car_ID': car, 'Driver': g['Driver'].iat[0], 'Team': g['Team'].iat[0],
                'Manufacturer': g['Manufacturer'].iat[0], 'Laps': int(sum(weights)), 'Stints': len(slopes),
                'Slope': float(np.average(slopes, weights=weights)),
            })
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    out['Field Slope'] = out.groupby('Race')['Slope'].transform('median')
    out['Rel (s/10 voltas)'] = (out['Slope'] - out['Field Slope']) * 10
    out = out.merge(df[['Race', 'Race Order', 'Venue']].drop_duplicates('Race'), on='Race', how='left')
    return out.sort_values(['Race Order', 'Rel (s/10 voltas)']).reset_index(drop=True)


def pace_drop_by(pdrop: pd.DataFrame, key: str, min_races: int = 1) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Per race median for each `key` (make / team / driver), and the season summary."""
    if pdrop.empty:
        return pd.DataFrame(), pd.DataFrame()
    per_race = (pdrop.dropna(subset=[key]).groupby(['Race', 'Race Order', key])['Rel (s/10 voltas)']
                .agg(['median', 'count']).reset_index()
                .rename(columns={'median': 'Rel', 'count': 'Cars'}))
    season = per_race.groupby(key).agg(
        Races=('Race', 'nunique'), Median=('Rel', 'median'), Mean=('Rel', 'mean'),
        Worse=('Rel', lambda s: int((s > 0).sum())),
    ).reset_index()
    season = season[season['Races'] >= min_races].sort_values('Median').reset_index(drop=True)
    season.insert(0, '#', np.arange(1, len(season) + 1))
    return per_race, season


def default_min_races(n_races: int) -> int:
    return max(1, math.ceil(n_races * 0.5))


# ---------------------------------------------------------------------------
# Colored tables (empty cells stay blank: Streamlit shows NaN as "None" otherwise)
# ---------------------------------------------------------------------------
def heat_styler(num: pd.DataFrame, fmt: str = '{:.2f}', cmap: str = 'RdYlGn_r',
                vmin: float | None = None, vmax: float | None = None, outline_zero: bool = False,
                outline: pd.DataFrame | None = None, text: pd.DataFrame | None = None,
                muted: pd.DataFrame | None = None):
    """
    Styler showing `num` as text, colored by value, with '—' for missing values.
    outline: cells to draw in bold with a border; text: labels to show instead of the numbers;
    muted: cells shown without color and struck through (e.g. discarded results).
    """
    import matplotlib
    import matplotlib.colors as mcolors

    vals = num.to_numpy(dtype=float)
    finite = vals[np.isfinite(vals)]
    lo = vmin if vmin is not None else (finite.min() if finite.size else 0.0)
    hi = vmax if vmax is not None else (finite.max() if finite.size else 1.0)
    if hi <= lo:
        hi = lo + 1e-9
    cm = matplotlib.colormaps[cmap]
    if text is None:
        text = num.apply(lambda col: col.map(lambda v: '—' if pd.isna(v) else fmt.format(v)))
    else:
        text = text.reindex_like(num).fillna('—').astype(str)

    def css(v):
        if pd.isna(v):
            return 'color: #9c9c9c'
        rgba = cm(min(1.0, max(0.0, (v - lo) / (hi - lo))))
        r, g, b = rgba[:3]
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        out = f'background-color: {mcolors.to_hex(rgba)}; color: {"#000" if lum > 0.55 else "#fff"}'
        if outline_zero and v == 0:
            out += '; font-weight: 700; border: 2px solid black'
        return out

    styles = num.apply(lambda col: col.map(css))
    if outline is not None:
        o = outline.reindex_like(num).fillna(False).astype(bool)
        styles = styles.where(~o, styles + '; font-weight: 700; border: 2px solid black')
    if muted is not None:
        m = muted.reindex_like(num).fillna(False).astype(bool)
        styles = styles.where(~m, 'color: #9c9c9c; font-style: italic')
    return text.style.apply(lambda _: styles, axis=None)
