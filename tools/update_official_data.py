"""
Update the official Stock Car Pro data used by the app (grids, results, championships).

Downloads, from the timing provider's site (crono.audacetech.com.br), the Grid PDF and
the Resultado PDF of every race of the season and the three championship PDFs
(drivers, teams, manufacturers), reads them and writes:

    Data/Y26/Official/results.csv          one row per car per race: grid, finish, status
    Data/Y26/Official/race_notes.csv       penalty notes printed on each grid and result
    Data/Y26/Official/championship.csv     points per race of each driver / team / make
                                           (Type 'pole': the pole points, which count for race 1)
    Data/Y26/Official/championship_totals.csv
    Data/Y26/Official/sources.csv          which PDF each race came from

Run it after each round (the app does not need pdfplumber, only this script does):

    pip install pdfplumber
    python tools/update_official_data.py            # 2026
    python tools/update_official_data.py --year 2026 --seed <url of any round page>
"""

import argparse
import html
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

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


def race_files(round_no: int, url: str) -> list[dict]:
    """Grid PDF and Resultado PDF links of each race on a round page."""
    page = _get(url).decode('utf-8', 'replace')
    toks = re.finditer(r'<div class="sg-nome"><b>(.*?)</b></div>|<a class="fbtn" href="([^"]+)"[^>]*>(.*?)</a>', page)
    session, files = None, []
    for m in toks:
        if m.group(1) is not None:
            session = html.unescape(re.sub('<[^>]+>', '', m.group(1))).strip()
            continue
        label = html.unescape(m.group(3)).replace('↓', '').strip()
        if label not in ('Resultado PDF', 'Grid PDF') or not session:
            continue
        if session == 'Prova 1':
            tag = 'R1'
        elif session == 'Prova 2':
            tag = 'R2'
        elif session.lower().startswith('endurance'):
            tag = 'ES' if re.search(r'segment|20v', session, re.I) else 'End'
        else:
            continue
        files.append({'round': round_no, 'tag': tag, 'kind': 'grid' if label == 'Grid PDF' else 'result',
                      'url': urllib.parse.urljoin(url, m.group(2)), 'session': session})
    return files


def race_id(round_no: int, tag: str) -> str:
    return f'ET{round_no:02d} ' + {'End': 'End.', 'ES': 'ES'}.get(tag, tag)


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
def build(year: int, seed: str, cache: Path, out_dir: Path) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    sources, results, gnotes = [], [], []
    for rnd, url in round_pages(seed, year):
        files = race_files(rnd, url)
        if not files:
            print(f'ET{rnd:02d}: no race documents yet')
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
            m.loc[m['Status'].isna() & m['Grid Slot'].notna(), 'Status'] = 'Não largou'
            # Grid position = order among the cars lined up on the grid (slot 1 is often left empty)
            m['Grid'] = m['Grid Slot'].rank(method='first')
            m['Race'], m['Round'], m['Race Tag'] = rid, rnd, tag
            results.append(m)
            print(f'{rid}: grid {len(g)} cars, result {len(r)} cars')
    res = pd.concat(results, ignore_index=True)
    # make of each car: its own code, else the code it had in other races
    code = res.dropna(subset=['Make Code']).groupby('Car_ID')['Make Code'].agg(lambda s: s.mode().iat[0])
    res['Make Code'] = res['Make Code'].fillna(res['Car_ID'].map(code))
    res['Make'] = res['Make Code'].map(MAKE_CODES)
    cols = ['Race', 'Round', 'Race Tag', 'Car_ID', 'Grid Name', 'Make', 'Grid Slot', 'Grid', 'Finish', 'Status', 'Laps']
    res = res[cols].sort_values(['Round', 'Race Tag', 'Finish', 'Grid'], na_position='last')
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


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--year', type=int, default=2026)
    ap.add_argument('--seed', help='URL of any round page of the season (its calendar lists every round)')
    ap.add_argument('--cache', default=str(ROOT / '.official_cache'))
    a = ap.parse_args()
    seed = a.seed or SEEDS.get(a.year)
    if not seed:
        sys.exit('Pass --seed with the URL of a round page of that season.')
    out_dir = ROOT / 'Data' / f'Y{a.year % 100}' / 'Official'
    build(a.year, seed, Path(a.cache), out_dir)


if __name__ == '__main__':
    main()
