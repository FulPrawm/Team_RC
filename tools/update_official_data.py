"""
Update the Stock Car Pro data used by the app from the timing provider (crono.audacetech.com.br).

1. Lap by lap ("Volta a Volta CSV" of every session) -> the same Excel files as before:
       Data/Y26/Excel_Files/Races/ET12_Interlagos_II/ET12_R1.xlsx               (R1, R2, Endurance)
       Data/Y26/Excel_Files/Practice_And_Qualy/ET12_Interlagos_II/ET12_TL1.xlsx  (SD, TL, Q, WU...)
   plus ET12_Q1 (Q1 G1 + Q1 G2) and ET12_Q (every qualifying session) once qualifying is over.
   Existing files are never overwritten (unless --overwrite), so files edited by hand stay as they are.
   By default only the round in progress and newer rounds are imported (see --round / --all-rounds).

2. Official documents -> Data/Y26/Official/*.csv (all rounds, rebuilt every time):
       results.csv              grid (Grid PDF, with pre-race penalties) and official finish of every race
       race_notes.csv           penalty notes printed on each grid and result
       championship.csv         points per race of each driver / team / make
                                (Type 'pole': the pole points, which count for race 1)
       championship_totals.csv  official totals and discards
       sources.csv              which PDF each race came from

3. Checks: championship rows add up to the printed totals and discards, and finishing positions
   match the points scale. Problems are printed and written to the --summary file.

Run it after each session or round (the app itself does not need pdfplumber):

    pip install pandas openpyxl pdfplumber
    python tools/update_official_data.py
    python tools/update_official_data.py --round 12 --overwrite     # rebuild one round's Excel files
    python tools/update_official_data.py --skip-laps                 # official documents only

The GitHub workflow .github/workflows/update-data.yml runs it on a schedule and opens a pull request.
"""

import argparse
import functools
import csv
import html
import io
import re
import sys
import unicodedata
import time
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd
import pdfplumber

SITE = 'https://crono.audacetech.com.br'
SEEDS = {2026: f'{SITE}/resultados/2026/interlagos-12-etapa-stock-car-pro/'}
MAKE_CODES = {'Q': 'Mitsubishi', 'A': 'Chevrolet', 'S': 'Toyota'}
ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------
def _get(url: str, tries: int = 4) -> bytes:
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Team_RC data update)'})
    for i in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except OSError:
            if i == tries - 1:
                raise
            time.sleep(2 * (i + 1))


def round_pages(seed: str, year: int) -> list[tuple[int, str]]:
    """Stock Car Pro round pages of the season, from the calendar printed on any round page."""
    page = _get(seed).decode('utf-8', 'replace')
    out = {}
    for href in re.findall(r'href="([^"]*resultados/%d/[^"]+)"' % year, page):
        slug = href.rstrip('/').split('/')[-1]
        if re.search(r'light|-sl$|f4|tcr|turismo|-tn$|-tc[bs]$', slug, re.I):
            continue
        if not re.search(r'stock|-sp$', slug, re.I):
            continue
        m = re.search(r'-(\d+)-etapa', slug) or re.match(r'(\d+)-', slug)
        if m:
            out[int(m.group(1))] = urllib.parse.urljoin(seed, href)
    return sorted(out.items())


@functools.lru_cache(maxsize=None)
def round_page(url: str) -> tuple[str, list[dict]]:
    """Venue name and every (session, label, url) link of a round page."""
    page = _get(url).decode('utf-8', 'replace')
    m = re.search(r'<title>(.*?)</title>', page, re.S)
    parts = [p.strip() for p in html.unescape(m.group(1)).split('—')] if m else []
    venue = parts[1] if len(parts) >= 3 else ''
    toks = re.finditer(r'<div class="sg-nome"><b>(.*?)</b></div>|<a class="fbtn" href="([^"]+)"[^>]*>(.*?)</a>', page)
    session, items = None, []
    for t in toks:
        if t.group(1) is not None:
            session = html.unescape(re.sub('<[^>]+>', '', t.group(1))).strip()
            continue
        if session:
            items.append({'session': session, 'label': html.unescape(t.group(3)).replace('↓', '').strip(),
                          'url': urllib.parse.urljoin(url, t.group(2))})
    return venue, items


def race_tag(session: str) -> str | None:
    if session == 'Prova 1':
        return 'R1'
    if session == 'Prova 2':
        return 'R2'
    if session.lower().startswith('endurance'):
        return 'ES' if re.search(r'segment|20v', session, re.I) else 'End'
    return None


def race_files(round_no: int, items: list[dict]) -> list[dict]:
    """Grid PDF and Resultado PDF links of each race of a round."""
    files = []
    for it in items:
        tag = race_tag(it['session'])
        if tag and it['label'] in ('Resultado PDF', 'Grid PDF'):
            files.append({'round': round_no, 'tag': tag, 'kind': 'grid' if it['label'] == 'Grid PDF' else 'result',
                          'url': it['url'], 'session': it['session']})
    return files


def race_id(round_no: int, tag: str) -> str:
    return f'ET{round_no:02d} ' + {'End': 'End.', 'ES': 'ES'}.get(tag, tag)


# ---------------------------------------------------------------------------
# Lap by lap (Volta a Volta CSV) -> Excel files of the app
# ---------------------------------------------------------------------------
LAP_COLUMNS = ['Car_ID', 'Lap', 'Lap Tm (S)', 'Crossing Time', 'S1 Tm', 'S2 Tm', 'S3 Tm', 'SPT', 'Avg Speed']
SESSION_STEMS = [  # session name on the round page -> file name of the app
    (r'^shakedown titulares', 'SD1'), (r'^shakedown convidados', 'SD2'), (r'^shakedown', 'SD'),
    (r'^treino livre (\d)', 'TL{}'), (r'^warm', 'WU'),
    (r'^classifica\w* q1 g(\d)', 'Q1G{}'), (r'^classifica\w* q1 titulares', 'Q1'),
    (r'^classifica\w* q2 convidados', 'Q2'), (r'^classifica\w* q(\d)$', 'Q{}'),
    (r'^prova (\d)', 'R{}'), (r'^endurance$', 'Endurance'),
]
RACE_STEM = re.compile(r'^(R\d|Endurance)$')
QUALI_STEM = re.compile(r'^Q\d(G\d)?$')


def session_stem(session: str) -> str | None:
    for pat, fmt in SESSION_STEMS:
        m = re.match(pat, session.strip(), re.I)
        if m:
            return fmt.format(*m.groups())
    return None


def _secs(v: str) -> float:
    v = (v or '').strip()
    if not v:
        return np.nan
    parts = v.split(':')
    try:
        out = float(parts[-1])
        for i, p in enumerate(reversed(parts[:-1])):
            out += float(p) * 60 ** (i + 1)
        return out
    except ValueError:
        return np.nan


def _speed(v: str) -> float:
    try:
        return float((v or '').strip().replace(',', '.'))
    except ValueError:
        return np.nan


def _time_of_day(v: str) -> str | None:
    """'08:01:51.978' / '8:42.673' -> '8:01:51.978' / '0:08:42.673' (what pandas.to_timedelta reads)."""
    t = _secs(v)
    if np.isnan(t):
        return None
    h, rest = divmod(t, 3600)
    m, sec = divmod(rest, 60)
    return f'{int(h)}:{int(m):02d}:{sec:06.3f}'


def parse_laps_csv(data: bytes) -> pd.DataFrame:
    """Volta a Volta CSV: a line '121 - DRIVER - Stock Car Pro' starts each car, then one row per lap."""
    text = data.decode('utf-8-sig', 'replace')
    reader = csv.reader(io.StringIO(text))
    header = next(reader, [])
    if 'Lap Tm' not in header:
        raise ValueError('not a lap-by-lap CSV')
    idx = {h: i for i, h in enumerate(header)}
    rows, car = [], None
    for r in reader:
        if not any(x.strip() for x in r):
            continue
        if len(r) == 1:
            m = re.match(r'\s*(\d+)\s*-', r[0])
            car = int(m.group(1)) if m else None
            continue
        if car is None:
            continue
        g = lambda k: r[idx[k]] if k in idx and idx[k] < len(r) else ''
        rows.append({'Car_ID': car, 'Lap': int(g('Lap')), 'Lap Tm (S)': _secs(g('Lap Tm')),
                     'Crossing Time': _time_of_day(g('Time of Day')), 'S1 Tm': _secs(g('S1 Tm')),
                     'S2 Tm': _secs(g('S2 Tm')), 'S3 Tm': _secs(g('S3 Tm')), 'SPT': _speed(g('SPT')),
                     'Avg Speed': _speed(g('Speed'))})
    return pd.DataFrame(rows, columns=LAP_COLUMNS)


def _plain(s: str) -> str:
    return unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()


def round_folder(excel_root: Path, rnd: int, venue: str) -> str:
    """Existing folder of the round, or a new one named after the venue (ET12_Interlagos_II)."""
    folders = {d.name for kind in ('Races', 'Practice_And_Qualy') if (excel_root / kind).exists()
               for d in (excel_root / kind).iterdir() if d.is_dir()}
    for name in sorted(folders):
        if re.match(rf'ET{rnd:02d}_', name):
            return name
    base = re.sub(r'\s+', '_', venue.strip()) or f'Etapa{rnd}'
    visits = sum(1 for n in folders if '_' in n and _plain(re.sub(r'_(I|II|III|IV)$', '', n.split('_', 1)[1])) == _plain(base))
    roman = ['', '_II', '_III', '_IV', '_V']
    return f'ET{rnd:02d}_{base}{roman[min(visits, 4)]}'


def _signature(df: pd.DataFrame) -> set:
    return set(zip(df['Car_ID'], df['Lap'], df['Lap Tm (S)'].round(3)))


def _owner_of_duplicate(a: dict, b: dict, sessions: list[dict]) -> dict | None:
    """
    Two qualifying links with the same file: when one of them is a Q1 group and the laps
    have no car of the other Q1 group, the file is that Q1 group's (Q2 always has cars of
    both groups). Returns the session the file belongs to, or None when it can't be told.
    """
    for grp, other in ((a, b), (b, a)):
        m = re.fullmatch(r'Q1G(\d)', grp['stem'])
        if not m or not re.fullmatch(r'Q\d', other['stem']):
            continue
        rest = [x for x in sessions if re.fullmatch(r'Q1G\d', x['stem']) and x['stem'] != grp['stem']]
        if rest and all(not (set(grp['df']['Car_ID']) & set(x['df']['Car_ID'])) for x in rest):
            return grp
    return None


def _grows(path: Path, df: pd.DataFrame) -> bool:
    """A combined file (Q, Q1) is rewritten only when the new one adds laps to it, so it
    follows the sessions as they are published without undoing edits made by hand."""
    try:
        old = pd.read_excel(path)
    except Exception:
        return False
    key = ['Car_ID', 'Lap', 'Crossing Time']
    a = set(map(tuple, old[key].astype(str).values))
    b = set(map(tuple, df[key].astype(str).values))
    return a < b


def import_laps(rnd: int, venue: str, items: list[dict], excel_root: Path, cache: Path,
                overwrite: bool, log: dict) -> None:
    """Write the Excel file of every session of a round that has a Volta a Volta CSV."""
    folder = round_folder(excel_root, rnd, venue)
    sessions = []
    for it in items:
        if it['label'] != 'Volta a Volta CSV':
            continue
        stem = session_stem(it['session'])
        if stem is None:
            log['warnings'].append(f"ET{rnd:02d}: sessão não reconhecida, pulada: {it['session']}")
            continue
        raw = _get(it['url'])
        (cache / f'ET{rnd:02d}_{stem}.csv').write_bytes(raw)
        try:
            df = parse_laps_csv(raw)
        except ValueError:
            log['warnings'].append(f"ET{rnd:02d} {stem}: o link do CSV não traz um volta a volta ({it['url']})")
            continue
        if df.empty:
            continue
        sessions.append({'stem': stem, 'session': it['session'], 'df': df, 'sig': _signature(df)})

    # A link that points to another session's file: same laps as another session
    skip = set()
    for i, a in enumerate(sessions):
        for b in sessions[i + 1:]:
            inter = len(a['sig'] & b['sig'])
            if inter / max(1, len(a['sig'] | b['sig'])) < 0.9:
                small, big = (a, b) if len(a['sig']) <= len(b['sig']) else (b, a)
                if inter / max(1, len(small['sig'])) >= 0.9:
                    log['warnings'].append(f"ET{rnd:02d} {big['stem']} ({big['session']}): o CSV publicado também traz "
                                           f"as voltas de {small['stem']}; importado como publicado")
                continue
            ra, rb = bool(RACE_STEM.match(a['stem'])), bool(RACE_STEM.match(b['stem']))
            owner = _owner_of_duplicate(a, b, sessions)
            if ra != rb:
                bad = [b if ra else a]
            elif owner is not None:
                bad = [b if owner is a else a]
            else:
                bad = [a, b]
            for x in bad:
                skip.add(x['stem'])
                other = b if x is a else a
                why = (f"a Audace publicou no link dele o arquivo de {other['stem']} (os carros são os do "
                       f"{other['stem']}), então {x['stem']} ficou de fora" if owner is not None and len(bad) == 1
                       else f"o CSV publicado tem as mesmas voltas de {other['stem']}, então não foi importado")
                log['warnings'].append(f"ET{rnd:02d} {x['stem']} ({x['session']}): {why}")
    sessions = [x for x in sessions if x['stem'] not in skip]

    # Combined qualifying files, as the app's folders always had them
    by_stem = {x['stem']: x['df'] for x in sessions}
    quali = [x['stem'] for x in sessions if QUALI_STEM.match(x['stem'])]
    done_quali = any(RACE_STEM.match(x['stem']) for x in sessions) or 'Q3' in by_stem
    extra = []
    if 'Q1' not in by_stem and {'Q1G1', 'Q1G2'} <= set(by_stem) and ('Q2' in by_stem or done_quali):
        extra.append(('Q1', pd.concat([by_stem['Q1G1'], by_stem['Q1G2']], ignore_index=True)
                      .drop_duplicates(['Car_ID', 'Lap', 'Lap Tm (S)', 'Crossing Time'])))
    if done_quali and quali:
        extra.append(('Q', pd.concat([by_stem[q] for q in quali], ignore_index=True)
                      .drop_duplicates(['Car_ID', 'Lap', 'Lap Tm (S)', 'Crossing Time'])))

    combined = {stem for stem, _ in extra}
    for stem, df in [(x['stem'], x['df']) for x in sessions] + extra:
        kind = 'Races' if RACE_STEM.match(stem) else 'Practice_And_Qualy'
        out = excel_root / kind / folder / f'ET{rnd:02d}_{stem}.xlsx'
        # the session is already there, even under another round prefix (e.g. ET08_SD1 in ET09's folder)
        same = [f for f in out.parent.glob(f'ET*_{stem}.xlsx')] if out.parent.exists() else []
        if same and not overwrite and not (stem in combined and _grows(same[0], df)):
            log['kept'].append(str(same[0].relative_to(excel_root)))
            continue
        updated = bool(same)
        out = same[0] if same else out
        out.parent.mkdir(parents=True, exist_ok=True)
        df.to_excel(out, index=False, sheet_name='Laps')
        log['written'].append(f"`{out.relative_to(excel_root)}` ({df['Car_ID'].nunique()} carros, {len(df)} voltas)"
                              + (' — atualizado com as sessões novas' if updated else ''))


# ---------------------------------------------------------------------------
# PDF parsing
# ---------------------------------------------------------------------------
def _lines(words, tol=2.0):
    """Group words into lines by their top coordinate."""
    lines = []
    for w in sorted(words, key=lambda w: (round(w['top']), w['x0'])):
        for ln in lines:
            if abs(ln['top'] - w['top']) <= tol and abs(ln['size'] - w['size']) < 0.5:
                ln['words'].append(w)
                break
        else:
            lines.append({'top': w['top'], 'size': w['size'], 'words': [w]})
    for ln in lines:
        ln['words'].sort(key=lambda w: w['x0'])
    return lines


def parse_grid(path: Path) -> tuple[list[dict], list[str]]:
    """Cars on the grid with their slot number, and the notes printed on the grid."""
    cars, notes = [], []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            words = page.extract_words(x_tolerance=1.5, extra_attrs=['size'])
            slots = [w for w in words if re.fullmatch(r'\d+', w['text']) and 10 <= w['size'] <= 14 and w['x0'] > 60]
            small = [w for w in words if 6 <= w['size'] <= 9.5]
            for ln in _lines(small):
                # a box can hold two cars side by side? no: split a line into runs separated by big gaps
                runs, cur = [], [ln['words'][0]]
                for w in ln['words'][1:]:
                    if w['x0'] - cur[-1]['x1'] > 40:
                        runs.append(cur)
                        cur = [w]
                    else:
                        cur.append(w)
                runs.append(cur)
                for run in runs:
                    text = ' '.join(w['text'] for w in run)
                    m = re.fullmatch(r'(\d+) ([A-ZÀ-Ü][A-ZÀ-Ü .\'/-]+)', text)
                    if not m:
                        continue
                    x0, x1, top = run[0]['x0'], run[-1]['x1'], ln['top']
                    cands = [s for s in slots if 0 < top - s['top'] < 30 and x0 - 80 <= s['x0'] <= x1 + 80]
                    if not cands:
                        continue
                    slot = min(cands, key=lambda s: (top - s['top']) + abs((s['x0'] + s['x1']) / 2 - (x0 + x1) / 2) / 10)
                    cars.append({'Car_ID': int(m.group(1)), 'Grid Name': m.group(2).strip(), 'Grid Slot': int(slot['text'])})
            for raw in (page.extract_text() or '').split('\n'):
                if re.match(r'^\s*#\d+', raw) or re.search(r'POSI[ÇC][ÕO]ES|LARGA|PIT LANE|BOX', raw):
                    if raw.strip() not in notes:
                        notes.append(raw.strip())
    seen, out = set(), []
    for c in sorted(cars, key=lambda c: c['Grid Slot']):
        if c['Car_ID'] not in seen:
            seen.add(c['Car_ID'])
            out.append(c)
    return out, notes


_TIME = r'(?:\d+:)?\d+:\d+\.\d+|\d+\.\d+'
RE_CLASSIFIED = re.compile(rf'^(?P<pos>\d+) (?P<car>\d+) (?:(?P<rest>.*?) )?(?P<code>[QAS]) (?P<laps>\d+) (?P<time>{_TIME})\b')
RE_NOT_CLASS = re.compile(rf'^(?:(?P<dq>DQ|DSQ|EXC|DNS) )?(?P<car>\d+) (?:(?P<rest>.*?) )?(?P<code>[QAS12]) (?P<laps>\d+)(?: (?P<time>{_TIME}|DQ|DNF|DNS|0,00))?\b')


def parse_result(path: Path) -> tuple[list[dict], list[str]]:
    rows, notes, section = [], [], 'classified'
    with pdfplumber.open(path) as pdf:
        text = '\n'.join((p.extract_text() or '') for p in pdf.pages)
    in_ann = False
    for raw in text.split('\n'):
        line = raw.strip()
        if line.startswith('Not classified'):
            section, in_ann = 'nc', False
            continue
        if line.startswith('Announcements'):
            in_ann = True
            continue
        if line.startswith('Best Lap') or line.startswith('ASSINADO'):
            in_ann = False
            continue
        if in_ann:
            if line and not re.match(r'^\d+ª Etapa|^\d{2}-\d{2}-\d{4}|^Pos #|^Team$|^\(km/h\)', line):
                notes.append(line)
            continue
        if section == 'classified':
            m = RE_CLASSIFIED.match(line)
            if m:
                rows.append({'Car_ID': int(m['car']), 'Finish': int(m['pos']), 'Status': 'Classificado',
                             'Laps': int(m['laps']), 'Make Code': m['code'], 'Result Text': m['rest'] or ''})
        else:
            m = RE_NOT_CLASS.match(line)
            if m:
                dq = m['dq']
                rows.append({'Car_ID': int(m['car']), 'Finish': None,
                             'Status': 'Desclassificado' if dq else ('Não largou' if int(m['laps']) == 0 else 'Não classificado'),
                             'Laps': int(m['laps']), 'Make Code': m['code'] if m['code'] in MAKE_CODES else None,
                             'Result Text': m['rest'] or ''})
    return rows, notes


def _header_and_rows(page, header_word: str, label_re: str):
    """Header words (the column labels may sit on a second header line) and the rows of characters below."""
    words = page.extract_words(x_tolerance=1, extra_attrs=['size'])
    hdr = [w for w in words if w['text'] == header_word]
    if not hdr:
        raise ValueError(f'header {header_word!r} not found')
    htop = hdr[0]['top']
    header = [w for w in words if abs(w['top'] - htop) < 3 or
              (re.fullmatch(label_re, w['text']) and -30 < w['top'] - htop < 30)]
    data_top = max(w['top'] for w in header) + 6
    chars = [c for c in page.chars if c['top'] > data_top - 8 and c['text'].strip()]
    big = [c for c in chars if c['size'] > 10]          # make logos (symbol font)
    rows = []
    for c in sorted((c for c in chars if c['size'] <= 10 and c['top'] > data_top), key=lambda c: c['top']):
        for r in rows:
            if abs(r['top'] - c['top']) < 3:
                r['chars'].append(c)
                break
        else:
            rows.append({'top': c['top'], 'chars': [c]})
    for c in big:
        mid = (c['top'] + c['bottom']) / 2
        near = [r for r in rows if abs((r['top'] + 4) - mid) < 14]
        if near:
            min(near, key=lambda r: abs((r['top'] + 4) - mid))['chars'].append(c)
    return header, rows


def _cell_text(chars, lo, hi):
    cs = sorted([c for c in chars if lo <= (c['x0'] + c['x1']) / 2 < hi], key=lambda c: c['x0'])
    text = ''.join(c['text'] for c in cs).strip()
    red = any(_is_red(c) for c in cs)
    green = any(_is_green(c) for c in cs)
    return text, red, green


def _rgb(c):
    col = c.get('non_stroking_color')
    if isinstance(col, (list, tuple)) and len(col) == 3:
        return col
    return (0, 0, 0)


def _is_red(c):
    r, g, b = _rgb(c)
    return r > 0.6 and g < 0.4 and b < 0.4


def _is_green(c):
    r, g, b = _rgb(c)
    return g > 0.4 and r < 0.4 and b < 0.5


def _num(text):
    return int(text) if re.fullmatch(r'\d+', text or '') else None


def parse_championship(path: Path, kind: str) -> tuple[list[dict], list[dict]]:
    """
    Points table of the drivers', teams' or makes' championship.
    Returns (events, totals). Events have one row per name per race, plus a "pole" row (pole points count for race 1).
    """
    events, totals = [], []
    with pdfplumber.open(path) as pdf:
        page = pdf.pages[0]
        total_col = 'Pontos' if kind == 'makes' else 'Soma'
        label_re = r'P1|P2|ES|END' if kind == 'makes' else r'\d+(ª|a)|\d+S'
        header, rows = _header_and_rows(page, total_col, label_re)
        hx = {w['text']: ((w['x0'] + w['x1']) / 2) for w in header}
        # Race columns in order, grouped by round
        labels = [w for w in header if re.fullmatch(label_re, w['text'])]
        labels.sort(key=lambda w: w['x0'])
        centers = [(w['x0'] + w['x1']) / 2 for w in labels]
        rounds, rnd, i = [], 0, 0
        while i < len(labels):
            rnd += 1
            pair = labels[i:i + 2]
            for j, w in enumerate(pair):
                t = w['text']
                tag = 'ES' if t in ('ES', '17S') or t.endswith('S') else ('End' if t == 'END' or (j == 1 and pair[0]['text'] in ('ES', '17S')) else f'R{j + 1}')
                rounds.append({'round': rnd, 'tag': tag, 'center': centers[i + j], 'label': t})
            i += 2
        half = 7.4
        total_x = hx.get(total_col)
        dsc_x = hx.get('Dsc')
        for r in rows:
            chars = r['chars']
            line = ''.join(c['text'] for c in sorted(chars, key=lambda c: c['x0']))
            if not re.search(r'\d', line):
                continue
            first_race_x = rounds[0]['center'] - half - 9
            logo = [c for c in chars if c['text'] in MAKE_CODES and c['size'] > 10]
            name_chars = sorted([c for c in chars if (c['x0'] + c['x1']) / 2 < first_race_x - 22 and c not in logo],
                                key=lambda c: c['x0'])
            if not name_chars:
                continue
            words = []
            for c in name_chars:
                if words and c['x0'] - words[-1]['x1'] < 1.5 and abs(c['top'] - words[-1]['top']) < 3:
                    words[-1]['text'] += c['text']
                    words[-1]['x1'] = c['x1']
                else:
                    words.append({'text': c['text'], 'x0': c['x0'], 'x1': c['x1'], 'top': c['top']})
            # merge words separated by a normal space into fields separated by big gaps
            fields, cur = [], None
            for w in words:
                if cur and w['x0'] - cur['x1'] < 6:
                    cur['text'] += ' ' + w['text']
                    cur['x1'] = w['x1']
                else:
                    cur = dict(w)
                    fields.append(cur)
            texts = [f['text'] for f in fields]
            # numbers printed right against the next field (position + team, car number + driver)
            split = []
            for t in texts:
                m = re.match(r'^(\d+) (\D.*)$', t)
                split += [m.group(1), m.group(2)] if m else [t]
            texts = split
            if not texts or not re.fullmatch(r'\d+', texts[0]):
                continue
            pos = int(texts[0])
            rec = {'Pos': pos, 'Make': MAKE_CODES[logo[0]['text']] if logo else None}
            if kind == 'drivers':
                if len(texts) < 4:
                    continue
                rec.update({'Car_ID': int(texts[1]), 'Name': texts[2], 'Team': texts[3]})
            elif kind == 'teams':
                rec.update({'Name': texts[1]})
            else:
                rec.update({'Name': rec['Make']})
            for k in rounds:
                text, red, green = _cell_text(chars, k['center'] - half, k['center'] + half)
                events.append({**rec, 'Round': k['round'], 'Event': race_id(k['round'], k['tag']), 'Type': 'race',
                               'Raw': text, 'Points': _num(text) or 0, 'Discarded': red, 'Locked': green})
            # pole points: the column just before each round's first race; they count for race 1
            for k in [k for k in rounds if k['tag'] in ('R1', 'ES')]:
                lo, hi = k['center'] - half - 16, k['center'] - half
                text, red, green = _cell_text(chars, lo, hi)
                if _num(text):
                    events.append({**rec, 'Round': k['round'], 'Event': race_id(k['round'], k['tag']), 'Type': 'pole',
                                   'Raw': text, 'Points': _num(text), 'Discarded': red, 'Locked': green})
            last_x = rounds[-1]['center'] + half
            tot_text, _, _ = _cell_text(chars, (total_x or last_x + 30) - 14, (total_x or last_x + 30) + 14)
            dsc_text = _cell_text(chars, dsc_x - 7, dsc_x + 7)[0] if dsc_x else ''
            totals.append({**rec, 'Discards': _num(dsc_text) or 0, 'Total': _num(tot_text)})
    return events, totals


# ---------------------------------------------------------------------------
# Build the CSVs
# ---------------------------------------------------------------------------
def build_official(year: int, seed: str, cache: Path, out_dir: Path, log: dict) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    before = _official_state(out_dir)
    sources, results, gnotes = [], [], []
    for rnd, url in round_pages(seed, year):
        files = race_files(rnd, round_page(url)[1])
        if not files:
            continue
        by_tag = {}
        for f in files:
            fn = cache / f"ET{rnd:02d}_{f['tag']}_{f['kind']}.pdf"
            fn.write_bytes(_get(f['url']))
            by_tag.setdefault(f['tag'], {})[f['kind']] = fn
            sources.append({'Race': race_id(rnd, f['tag']), 'Document': f['kind'], 'URL': f['url']})
        # The endurance segment starts from the endurance grid
        if 'ES' in by_tag and 'grid' not in by_tag['ES'] and 'grid' in by_tag.get('End', {}):
            by_tag['ES']['grid'] = by_tag['End']['grid']
        for tag, docs in by_tag.items():
            rid = race_id(rnd, tag)
            grid, notes = parse_grid(docs['grid']) if 'grid' in docs else ([], [])
            res, rnotes = parse_result(docs['result']) if 'result' in docs else ([], [])
            for n in notes:
                gnotes.append({'Race': rid, 'Document': 'grid', 'Note': n})
            for n in rnotes:
                gnotes.append({'Race': rid, 'Document': 'result', 'Note': n})
            g = pd.DataFrame(grid, columns=['Car_ID', 'Grid Name', 'Grid Slot'])
            r = pd.DataFrame(res, columns=['Car_ID', 'Finish', 'Status', 'Laps', 'Make Code', 'Result Text'])
            m = g.merge(r, on='Car_ID', how='outer')
            # On the grid but missing from the result: did not take the start
            # (only once the result is out: the grid of a race is published before it is run)
            if 'result' in docs:
                m.loc[m['Status'].isna() & m['Grid Slot'].notna(), 'Status'] = 'Não largou'
            else:
                log['official'].append(f'Grid oficial publicado, resultado ainda não: {rid}')
            # Grid position = order among the cars lined up on the grid (slot 1 is often left empty)
            m['Grid'] = m['Grid Slot'].rank(method='first')
            m['Race'], m['Round'], m['Race Tag'] = rid, rnd, tag
            results.append(m)
            print(f'{rid}: grid {len(g)} cars, result {len(r)} cars')
            if 'grid' in docs and 'result' in docs:
                no_grid = m[m['Grid Slot'].isna() & m['Status'].ne('Não largou')]['Car_ID'].tolist()
                if len(no_grid) > 2:
                    log['warnings'].append(f'{rid}: {len(no_grid)} carros do resultado não foram achados no grid')
    res = pd.concat(results, ignore_index=True)
    # make of each car: its own code, else the code it had in other races
    code = res.dropna(subset=['Make Code']).groupby('Car_ID')['Make Code'].agg(lambda s: s.mode().iat[0])
    res['Make Code'] = res['Make Code'].fillna(res['Car_ID'].map(code))
    res['Make'] = res['Make Code'].map(MAKE_CODES)
    cols = ['Race', 'Round', 'Race Tag', 'Car_ID', 'Grid Name', 'Make', 'Grid Slot', 'Grid', 'Finish', 'Status', 'Laps']
    res = res[cols].sort_values(['Round', 'Race Tag', 'Finish', 'Grid', 'Car_ID'], na_position='last')
    for c in ['Grid Slot', 'Grid', 'Finish', 'Laps']:
        res[c] = res[c].astype('Int64')
    res.to_csv(out_dir / 'results.csv', index=False)
    pd.DataFrame(gnotes).to_csv(out_dir / 'race_notes.csv', index=False)

    # Championships
    ev_all, tot_all = [], []
    base = f'{SITE}/arquivos/{year}/campeonatos/Stock_Campeonato_{year}_'
    for kind, name in [('drivers', 'Pilotos'), ('teams', 'Equipes'), ('makes', 'Marcas')]:
        fn = cache / f'Campeonato_{name}.pdf'
        fn.write_bytes(_get(base + name + '.pdf'))
        sources.append({'Race': '', 'Document': f'championship {kind}', 'URL': base + name + '.pdf'})
        ev, tot = parse_championship(fn, kind)
        for e in ev:
            e['Championship'] = kind
        for t in tot:
            t['Championship'] = kind
        ev_all += ev
        tot_all += tot
    ev = pd.DataFrame(ev_all)
    tot = pd.DataFrame(tot_all)
    # columns of races not run yet are printed as '.'
    ran = ev[ev['Raw'].fillna('').str.strip().isin(['', '.']) == False].groupby(['Championship', 'Event']).size()
    ev = ev[[(c, e) in ran.index for c, e in zip(ev['Championship'], ev['Event'])]]

    ev.to_csv(out_dir / 'championship.csv', index=False)
    tot.to_csv(out_dir / 'championship_totals.csv', index=False)
    pd.DataFrame(sources).to_csv(out_dir / 'sources.csv', index=False)
    print('written to', out_dir)

    after = _official_state(out_dir)
    new_races = [r for r in after['races'] if r not in before['races']]
    new_events = [e for e in after['events'] if e not in before['events']]
    if new_races:
        log['official'].append('Grid e resultado oficiais novos: ' + ', '.join(new_races))
    if new_events:
        log['official'].append('Campeonato atualizado com: ' + ', '.join(new_events))
    log['checks'] += check_official(out_dir)


def _official_state(out_dir: Path) -> dict:
    races, events = [], []
    if (out_dir / 'results.csv').exists():
        r = pd.read_csv(out_dir / 'results.csv')
        races = r.dropna(subset=['Finish'])['Race'].drop_duplicates().tolist()
    if (out_dir / 'championship.csv').exists():
        events = pd.read_csv(out_dir / 'championship.csv')['Event'].drop_duplicates().tolist()
    return {'races': races, 'events': events}


def check_official(out_dir: Path) -> list[tuple[bool, str]]:
    """Consistency checks of the extracted official data: (passed, message)."""
    out = []
    ev = pd.read_csv(out_dir / 'championship.csv')
    tot = pd.read_csv(out_dir / 'championship_totals.csv')
    res = pd.read_csv(out_dir / 'results.csv')
    names = {'drivers': 'pilotos', 'teams': 'equipes', 'makes': 'montadoras'}
    for kind, g in ev.groupby('Championship'):
        kept = g[~g['Discarded'].astype(bool)].groupby('Pos')['Points'].sum()
        alls = g.groupby('Pos')['Points'].sum()
        t = tot[tot['Championship'] == kind].set_index('Pos')
        bad = int(((kept.reindex(t.index).fillna(0) != t['Total']) |
                   ((alls - kept).reindex(t.index).fillna(0) != t['Discards'])).sum())
        out.append((bad == 0, f'Campeonato de {names.get(kind, kind)}: '
                               + ('todas as linhas somam o total impresso e os descartes'
                                  if bad == 0 else f'{bad} linhas não somam o total impresso')))
    drv = ev[(ev['Championship'] == 'drivers') & (ev['Type'] == 'race')]
    scorers = set(drv['Car_ID'].dropna().astype(int))
    cls = res.dropna(subset=['Finish'])
    cls = cls[cls['Car_ID'].isin(scorers)].copy()
    cls['Scoring Pos'] = cls.groupby('Race')['Finish'].rank(method='first')
    m = cls.merge(drv[['Event', 'Car_ID', 'Points']], left_on=['Race', 'Car_ID'], right_on=['Event', 'Car_ID'])
    m['Scale'] = m['Race Tag'].replace({'ES': 'R1', 'End': 'R2'})
    amb = m.groupby(['Scale', 'Scoring Pos'])['Points'].nunique()
    bad = amb[amb > 1]
    out.append((bad.empty, 'Resultados × pontos: cada posição de chegada vale sempre os mesmos pontos'
                if bad.empty else f'Resultados × pontos: {len(bad)} posições com pontos diferentes entre provas '
                                  '(conferir grid/resultado da etapa nova)'))
    return out


def lap_rounds(seed: str, year: int, excel_root: Path, only: list[int] | None, all_rounds: bool) -> list[tuple[int, str]]:
    """Rounds whose lap files to import: by default the newest round already in the repo (if it is
    still the newest on the site, i.e. in progress) and every newer round."""
    site = [(rnd, url) for rnd, url in round_pages(seed, year)
            if any(it['label'] == 'Volta a Volta CSV' for it in round_page(url)[1])]
    if only:
        return [x for x in site if x[0] in only]
    if all_rounds or not site:
        return site
    have = [int(m.group(1)) for kind in ('Races', 'Practice_And_Qualy') if (excel_root / kind).exists()
            for d in (excel_root / kind).iterdir() if (m := re.match(r'ET(\d+)_', d.name))]
    latest = max(have) if have else 0
    newest_site = max(r for r, _ in site)
    return [x for x in site if x[0] > latest or (x[0] == latest == newest_site)]


def write_summary(path: Path, log: dict) -> None:
    lines = ['## Dados novos da Audace', '']
    if log['written']:
        lines += ['### Volta a volta (Excel)', ''] + [f'- {w}' for w in log['written']] + ['']
    else:
        lines += ['Nenhum arquivo de volta a volta novo.', '']
    if log['official']:
        lines += ['### Documentos oficiais', ''] + [f'- {o}' for o in log['official']] + ['']
    if log['checks']:
        lines += ['### Conferências', ''] + [f"- {'✅' if ok else '⚠️'} {msg}" for ok, msg in log['checks']] + ['']
    if log['warnings']:
        lines += ['### Avisos', ''] + [f'- ⚠️ {w}' for w in log['warnings']] + ['']
    lines += ['Arquivos que já existiam no repositório não foram alterados, a não ser os combinados `Q` e `Q1` '
              'quando ganham voltas de sessões novas.', '']
    path.write_text('\n'.join(lines), encoding='utf-8')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--year', type=int, default=2026)
    ap.add_argument('--seed', help='URL of any round page of the season (its calendar lists every round)')
    ap.add_argument('--round', type=int, action='append', help='import the lap files of this round (repeatable)')
    ap.add_argument('--all-rounds', action='store_true', help='import the lap files of every round of the season')
    ap.add_argument('--overwrite', action='store_true', help='rewrite lap Excel files that already exist')
    ap.add_argument('--skip-laps', action='store_true', help='official documents only')
    ap.add_argument('--skip-official', action='store_true', help='lap files only')
    ap.add_argument('--summary', help='write a Markdown summary of what changed to this file')
    ap.add_argument('--cache', default=str(ROOT / '.official_cache'))
    a = ap.parse_args()
    seed = a.seed or SEEDS.get(a.year)
    if not seed:
        sys.exit('Pass --seed with the URL of a round page of that season.')
    data_dir = ROOT / 'Data' / f'Y{a.year % 100}'
    cache = Path(a.cache)
    cache.mkdir(parents=True, exist_ok=True)
    log = {'written': [], 'kept': [], 'official': [], 'checks': [], 'warnings': []}

    if not a.skip_laps:
        for rnd, url in lap_rounds(seed, a.year, data_dir / 'Excel_Files', a.round, a.all_rounds):
            venue, items = round_page(url)
            print(f'ET{rnd:02d} {venue}: lap files')
            import_laps(rnd, venue, items, data_dir / 'Excel_Files', cache, a.overwrite, log)
    if not a.skip_official:
        build_official(a.year, seed, cache, data_dir / 'Official', log)

    for w in log['written']:
        print('written:', w)
    for ok, msg in log['checks']:
        print('check:', 'OK ' if ok else 'FAIL', msg)
    for w in log['warnings']:
        print('WARNING:', w)
    if a.summary:
        write_summary(Path(a.summary), log)


if __name__ == '__main__':
    main()
