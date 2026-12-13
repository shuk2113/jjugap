"""쭈갑 물때: 바다 날씨 자료 모으기 (GitHub Actions에서 하루 8번 실행)

- 기상청 단기예보: 출항지 앞바다 격자의 풍속·풍향·파고·하늘·강수 (앞으로 약 3일, 1시간 간격)
- 국립해양조사원 조위관측소 최신 관측: 실제 수온(지금, 24시간 전)
  출항지 관측소에 수온이 없거나(센서 고장·점검) 서버가 응답하지 않으면 가까운 관측소 값을 쓰고, 어디 값인지 함께 적는다

결과는 앱이 읽는 data/weather.json 으로 저장한다 (예전 기본 출항지 8곳 · 수온 관측소 · 중기 해상예보 · 예보 지점 목록).
서해·남해·제주 해안의 예보 지점(wx_points.json, 항·포구를 약 12km 안으로 묶은 곳)마다 같은 형식의 예보·수온을 data/wx/<지점>.json 으로
따로 저장한다 (앱은 고른 출항지에서 가장 가까운 지점 파일만 받는다).
지도 화면(바다 위 내 위치)에서 쓰는 앞바다 격자 예보는 따로 data/seagrid.json 으로 저장한다 (약 10km 간격 바다 격자).
같은 격자마다 해양조사원 ROMS 수치예측모델의 시간별 흐름(방향·세기)과 수온도 담는다 (하루 몇 번만 새로 받음).
인증키는 GitHub 비밀 저장소(DATA_GO_KR_KEY)에서만 읽고, 로그나 파일에는 남기지 않는다.
"""
import json, math, os, re, sys, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
# 붙여넣을 때 섞여 들어간 띄어쓰기·줄바꿈은 모두 지운다
KEY = re.sub(r'\s+', '', os.environ.get('DATA_GO_KR_KEY', ''))
OUT = next((a for a in sys.argv[1:] if not a.startswith('--')), 'weather.json')

# 출항지별: 예보 받을 앞바다 지점(앞쪽부터 시도, 파고가 나오는 첫 격자를 씀)
#          수온 관측소(앞쪽이 가장 가까운 곳, 값이 없으면 다음 곳) · 중기 해상예보 해역
STATIONS = {
    # 인천 연안부두: 항구 앞(영종도 남쪽)은 섬에 가려 바람이 약하게 나와, 배가 실제 나가는 자월·승봉도 북쪽 바다로 판단 (사용자 2026-11-23)
    'incheon':    {'sea': [(37.30, 126.30), (37.35, 126.35)], 'obs': ['DT_0001', 'DT_0008'], 'mid': '12A20000'},             # 인천 → 안산
    'bangameori': {'sea': [(37.30, 126.48), (37.22, 126.36)], 'obs': ['DT_0008', 'DT_0001'], 'mid': '12A20000'},             # 안산 → 인천
    'yeongheung': {'sea': [(37.22, 126.36), (37.20, 126.30)], 'obs': ['DT_0043', 'DT_0008', 'DT_0001'], 'mid': '12A20000'},  # 영흥도 → 안산 → 인천
    'anheung':    {'sea': [(36.67, 126.05), (36.62, 126.00)], 'obs': ['DT_0067', 'DT_0025'], 'mid': '12A20000'},             # 안흥 → 보령
    # 오천항: 천수만 안은 바람이 약하게 나와, 원산도 바깥 바다로 판단 (사용자 2026-11-23, 해안 출항지 전수 점검과 같은 기준)
    'ocheon':     {'sea': [(36.4329, 126.2858), (36.40, 126.40)], 'obs': ['DT_0025', 'DT_0067'], 'mid': '12A20000'},             # 보령 → 안흥
    'hongwon':    {'sea': [(36.12, 126.42), (36.10, 126.35)], 'obs': ['DT_0051', 'DT_0025', 'DT_0018'], 'mid': '12A20000'},  # 서천마량 → 보령 → 군산
    'gunsan':     {'sea': [(35.95, 126.42), (35.90, 126.35)], 'obs': ['DT_0018', 'DT_0051', 'DT_0068'], 'mid': '12A30000'},  # 군산 → 서천마량 → 위도
    'gyeokpo':    {'sea': [(35.62, 126.38), (35.60, 126.30)], 'obs': ['DT_0068', 'DT_0018'], 'mid': '12A30000'},             # 위도 → 군산
}
# 지도 화면에서 '가장 가까운 수온'을 고를 때만 쓰는 먼 바다 관측소 (출항지 화면에는 쓰지 않음)
EXTRA_OBS = ['DT_0037', 'DT_0017']   # 어청도, 대산
# 관측소 위치 (지도에서 내 위치와의 거리를 보여 주려고 함께 저장)
OBS_POS = {'DT_0001': (37.451, 126.592), 'DT_0008': (37.192, 126.647), 'DT_0043': (37.238, 126.428), 'DT_0067': (36.674, 126.129),
           'DT_0025': (36.406, 126.486), 'DT_0051': (36.128, 126.495), 'DT_0018': (35.975, 126.563), 'DT_0068': (35.618, 126.301),
           'DT_0037': (36.117, 125.984), 'DT_0017': (37.007, 126.352)}
HERE = os.path.dirname(os.path.abspath(__file__))
SEA_CELLS = os.path.join(HERE, 'sea_cells.json')        # [격자x, 격자y, 위도, 경도] 서해 (ROMS 흐름·수온도)
SEA_CELLS_S = os.path.join(HERE, 'sea_cells_s.json')    # 남해·제주 (바람·파도만)
WX_POINTS = json.load(open(os.path.join(HERE, 'wx_points.json')))   # {지점: {name, pos, sea: [[위도, 경도]…], obs: [관측소…], mid}}
OBS_POS.update({k: tuple(v) for k, v in json.load(open(os.path.join(HERE, 'obs_pos.json'))).items()})
# 예전 기본 출항지 자리 (앱이 가장 가까운 예보 지점을 고를 때 쓰게 함께 저장)
BASE_POS = {'incheon': (37.45, 126.6), 'bangameori': (37.29, 126.57), 'yeongheung': (37.25, 126.47), 'anheung': (36.67, 126.13),
            'ocheon': (36.44, 126.52), 'hongwon': (36.15, 126.5), 'gunsan': (35.98, 126.56), 'gyeokpo': (35.62, 126.47)}
OBS_NEAR_KM = 150   # 센서 이상을 볼 때 비교할 이웃 관측소 거리 (먼 바다·제주와는 수온이 원래 다르다)
SEA_HOURS = 60     # 앞바다 격자 예보를 몇 시간치 담을지 (지난 6시간 포함)
OBS_FRESH_H = 12   # 이보다 오래된 수온은 '지금 수온'으로 쓰지 않는다
OBS_STALE_H = 3    # 평소 관측소가 이보다 오래 멈춰 있으면, 다음 관측소에 이보다 새 값이 있을 때 그 값을 쓴다
OBS_FAR_C = 6      # 다른 관측소들의 가운데값과 이만큼 넘게 다르면 센서 이상으로 본다


def ok_temp(w):
    """센서가 값을 못 낼 때 0.0을 보내는 경우가 있어 0 근처와 터무니없는 값은 버린다"""
    return w is not None and 0.5 < w < 33
KMA_URL = 'https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getVilageFcst'
OBS_URL = 'https://apis.data.go.kr/1192136/dtRecent/GetDTRecentApiService'
MID_URL = 'https://apis.data.go.kr/1360000/MidFcstInfoService/getMidSeaFcst'
MIDTA_URL = 'https://apis.data.go.kr/1360000/MidFcstInfoService/getMidTa'
# 중기 기온예보 구역(아침 최저·낮 최고, 4~10일 뒤): 출항지·포인트에서 가장 가까운 도시 (80km 안) · 사용자 2026-11-23 먼 날짜 체감
TA_REGS = [('11A00101', '백령도', 37.97, 124.63), ('11B20201', '인천', 37.47, 126.62), ('11C20101', '서산', 36.77, 126.49), ('21F10501', '군산', 36.00, 126.76),
           # 남해·제주 (2026-12-12): 기상청 지상관측 지점표의 예보구역코드 · 중기 기온을 못 주는 코드는 받은 게 없으면 저절로 빠진다
           ('21F20801', '목포', 34.82, 126.38), ('21F20201', '진도', 34.47, 126.26), ('11F20701', '흑산도', 34.69, 125.45), ('11F20302', '해남', 34.55, 126.57),
           ('11F20301', '완도', 34.40, 126.70), ('11F20303', '강진', 34.64, 126.78), ('11F20304', '장흥', 34.69, 126.92), ('11F20404', '보성', 34.76, 127.21),
           ('11F20403', '고흥', 34.62, 127.28), ('11F20401', '여수', 34.74, 127.74), ('11F20402', '광양', 34.94, 127.69), ('11H20405', '남해', 34.82, 127.93),
           ('11H20401', '통영', 34.85, 128.44), ('11H20403', '거제', 34.89, 128.60), ('11H20301', '창원', 35.17, 128.57), ('11H20201', '부산', 35.10, 129.03),
           ('11H20101', '울산', 35.58, 129.33), ('11G00201', '제주', 33.51, 126.53), ('11G00401', '서귀포', 33.25, 126.57), ('11G00101', '성산', 33.39, 126.88),
           ('11G00501', '고산', 33.29, 126.16),
           # 동해 (2026-12-13): 시험 실행으로 8곳 모두 받는 것 확인
           ('11D20401', '속초', 38.25, 128.56), ('11D20501', '강릉', 37.75, 128.89), ('11D20601', '동해', 37.51, 129.12), ('11H10101', '울진', 36.99, 129.41),
           ('11H10102', '영덕', 36.53, 129.41), ('11H10201', '포항', 36.03, 129.38), ('11H10202', '경주', 35.82, 129.20), ('11E00101', '울릉도', 37.48, 130.90)]
ROMS_URL = 'https://apis.data.go.kr/1192136/roms/GetRomsApiService'   # 해양조사원 ROMS 수치예측모델 (약 3km 격자, 1시간 간격, 약 7일)
ROMS_EVERY_H = 8   # ROMS 는 하루 한 번 새로 계산되므로 이 시간마다만 다시 받는다   # 중기 해상예보 (3~10일 뒤 날씨·파고)


def log(*a):
    print(*a, flush=True)


def note(msg, level='notice'):
    print(f'::{level}::{msg}', flush=True)


def get_json(url, params, tries=2, timeout=12):
    """공공데이터포털 호출. 키는 주소에 넣되 오류 메시지에는 키를 빼고 보여준다."""
    q = urllib.parse.urlencode(params, safe='')
    full = f'{url}?serviceKey={KEY}&{q}'
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(full, headers={'Accept': 'application/json'}), timeout=timeout) as r:
                body = r.read().decode('utf-8', 'replace')
            try:
                return json.loads(body)
            except json.JSONDecodeError:
                last = f'JSON 아님: {body[:200]}'
        except Exception as e:  # 네트워크·서버 오류는 잠시 뒤 다시
            last = f'{type(e).__name__}: {str(e)[:200]}'
        time.sleep(2)
    raise RuntimeError(f'{url.split("/")[-1]} {q} 실패 → {last}')


def unwrap(d):
    """응답이 response 로 감싸여 있거나 아닐 수 있어서 둘 다 받는다."""
    d = d.get('response', d)
    head = d.get('header', {})
    code = str(head.get('resultCode', ''))
    items = (((d.get('body') or {}).get('items') or {}) or {})
    items = items.get('item', []) if isinstance(items, dict) else items
    if isinstance(items, dict):
        items = [items]
    return code, head.get('resultMsg', ''), items or []


# 위경도 → 기상청 동네예보 격자 (기상청 공개 변환식, 람베르트 정각원추도법)
def to_grid(lat, lon):
    RE, GRID, SLAT1, SLAT2, OLON, OLAT, XO, YO = 6371.00877, 5.0, 30.0, 60.0, 126.0, 38.0, 43, 136
    D = math.pi / 180.0
    re = RE / GRID
    s1, s2, olon, olat = SLAT1 * D, SLAT2 * D, OLON * D, OLAT * D
    sn = math.log(math.cos(s1) / math.cos(s2)) / math.log(math.tan(math.pi * 0.25 + s2 * 0.5) / math.tan(math.pi * 0.25 + s1 * 0.5))
    sf = math.tan(math.pi * 0.25 + s1 * 0.5) ** sn * math.cos(s1) / sn
    ro = re * sf / math.tan(math.pi * 0.25 + olat * 0.5) ** sn
    ra = re * sf / math.tan(math.pi * 0.25 + lat * D * 0.5) ** sn
    th = lon * D - olon
    th = (th + 2 * math.pi) % (2 * math.pi)
    if th > math.pi:
        th -= 2 * math.pi
    th *= sn
    return int(ra * math.sin(th) + XO + 0.5), int(ro - ra * math.cos(th) + YO + 0.5)


def kma_base(now):
    """지금 받을 수 있는 가장 최근 발표 시각 (02·05·…·23시 발표, 10분 뒤부터 제공)"""
    c = now - timedelta(minutes=12)
    hours = [h for h in (2, 5, 8, 11, 14, 17, 20, 23) if h <= c.hour]
    if hours:
        return c.strftime('%Y%m%d'), f'{max(hours):02d}00'
    return (c - timedelta(days=1)).strftime('%Y%m%d'), '2300'


def prev_base(d, t):
    dt = datetime.strptime(d + t, '%Y%m%d%H%M') - timedelta(hours=3)
    return dt.strftime('%Y%m%d'), dt.strftime('%H%M')


SKY = {'1': 1, '3': 3, '4': 4}


def fetch_fcst(nx, ny, base):
    d, t = base
    for _ in range(3):   # 막 발표된 직후 자료가 없으면 한 단계 전 발표로
        code, msg, items = unwrap(get_json(KMA_URL, {'pageNo': 1, 'numOfRows': 1500, 'dataType': 'JSON', 'base_date': d, 'base_time': t, 'nx': nx, 'ny': ny}))
        if code in ('00', '0') and items:
            return (d, t), items
        log(f'  기상청 {d} {t} ({nx},{ny}) 자료 없음: {code} {msg}')
        d, t = prev_base(d, t)
    return None, []


def pack_fcst(items):
    """시각별 [풍속 m/s, 풍향 도, 파고 m, 하늘, 강수형태, 강수확률 %, 기온 ℃]"""
    by = {}
    for it in items:
        k = it['fcstDate'] + it['fcstTime'][:2]
        by.setdefault(k, {})[it['category']] = it['fcstValue']
    out = {}
    for k, c in sorted(by.items()):
        def num(cat):
            try:
                return round(float(c[cat]), 1)
            except (KeyError, ValueError, TypeError):
                return None
        wav = num('WAV')
        if wav is not None and wav < 0:
            wav = None
        out[k] = [num('WSD'), num('VEC'), wav, SKY.get(str(c.get('SKY', '')), None), int(num('PTY') or 0), num('POP'), num('TMP')]
    return out


def fetch_obs(code, now, prev_hist):
    """관측소 하나의 오늘 매시 관측에서 가장 최근 수온(값이 있는 것). 24시간 전 값은 지난 실행들에서 모아 둔 기록(hist)에서 찾는다.
    돌려주는 것: (결과 또는 None, 'ok'|'timeout'|'error'|'empty')"""
    c = msg = None
    for k in range(2):   # 해양조사원 서버가 잠깐씩 '알 수 없는 오류'를 낼 때가 있어 한 번 더
        try:
            raw = get_json(OBS_URL, {'type': 'json', 'obsCode': code, 'reqDate': now.strftime('%Y%m%d'), 'min': 60, 'pageNo': 1, 'numOfRows': 30}, tries=1, timeout=20)
        except RuntimeError as e:
            if k == 0:   # 응답이 없으면 잠시 쉬고 한 번 더 (서버가 잠깐씩 멈출 때가 있다)
                time.sleep(6)
                continue
            note(f'수온 {code}: 두 번 다 응답 없음 ({str(e)[-80:]})', 'warning')
            return None, 'timeout'
        c, msg, items = unwrap(raw)
        if items:
            break
        if k == 0:
            time.sleep(3)
    else:
        note(f'수온 {code}: 결과코드 {c} {msg}', 'warning')
        return None, 'error'
    def f(v):
        try:
            return round(float(v), 1)
        except (TypeError, ValueError):
            return None
    name = next((r.get('obsvtrNm') for r in items if r.get('obsvtrNm')), None)
    def points(rows):
        pts = []
        for r in rows:
            t = str(r.get('obsrvnDt') or r.get('obsrvn_dt') or r.get('record_time') or '')[:16].replace('T', ' ')
            w = f(r.get('wtem', r.get('water_temp')))
            if t and w is not None and ok_temp(w):
                pts.append((t, w))
        return pts
    hist = {h[0]: h[1] for h in (prev_hist or []) if ok_temp(h[1])}
    hist.update(dict(points(items)))
    keep = (now - timedelta(hours=48)).strftime('%Y-%m-%d %H:%M')
    def near24(h):
        if not h:
            return None
        t_last = datetime.strptime(max(h), '%Y-%m-%d %H:%M').replace(tzinfo=KST) - timedelta(hours=24)
        c = [(abs((datetime.strptime(k, '%Y-%m-%d %H:%M').replace(tzinfo=KST) - t_last).total_seconds()), v) for k, v in h.items()]
        c = [x for x in c if x[0] <= 90 * 60]
        return min(c)[1] if c else None
    # 24시간 전 값이 기록에 없으면(처음 실행 등) 어제 관측을 한 번 더 받아 채운다
    if hist and near24(hist) is None:
        try:
            raw2 = get_json(OBS_URL, {'type': 'json', 'obsCode': code, 'reqDate': (now - timedelta(days=1)).strftime('%Y%m%d'), 'min': 60, 'pageNo': 1, 'numOfRows': 30}, tries=1, timeout=20)
            hist.update(dict(points(unwrap(raw2)[2] or [])))
        except RuntimeError:
            pass
    hist = dict(sorted((k, v) for k, v in hist.items() if k >= keep))
    if not hist:
        note(f'수온 {code}({name}): 수온 값이 비어 있음', 'warning')
        return {'name': name, 'hist': []}, 'empty'
    t = max(hist); w = hist[t]
    return {'name': name, 't': t, 'wtem': w, 'wtem24': near24(hist), 'hist': [[k, v] for k, v in hist.items()]}, 'ok'


def mid_tmfc(now):
    """중기예보 발표 시각: 06시·18시 (조금 늦게 올라오는 것을 감안해 20분 여유)"""
    t = now - timedelta(minutes=20)
    if t.hour >= 18:
        return t.strftime('%Y%m%d') + '1800'
    if t.hour >= 6:
        return t.strftime('%Y%m%d') + '0600'
    return (t - timedelta(days=1)).strftime('%Y%m%d') + '1800'


def fetch_mid(reg, now):
    """{'tmFc', 'days': {YYYYMMDD: {'am': [날씨, 파고최저, 파고최고], 'pm': [...]} 또는 {'d': [...]}}}"""
    tm = mid_tmfc(now)
    for _ in range(2):
        try:
            raw = get_json(MID_URL, {'pageNo': 1, 'numOfRows': 10, 'dataType': 'JSON', 'regId': reg, 'tmFc': tm})
        except RuntimeError as e:
            note(f'중기 해상예보 {reg}: {str(e)[-120:]}', 'warning'); return None
        c, msg, items = unwrap(raw)
        if items:
            break
        note(f'중기 해상예보 {reg} {tm}: {c} {msg} {json.dumps(raw, ensure_ascii=False)[:160]}', 'warning')
        d = datetime.strptime(tm, '%Y%m%d%H%M') - timedelta(hours=12)
        tm = d.strftime('%Y%m%d%H%M')
    else:
        return None
    it = items[0]
    base = datetime.strptime(tm[:8], '%Y%m%d')
    days = {}
    def num(v):
        try:
            return round(float(v), 1)
        except (TypeError, ValueError):
            return None
    for k, v in it.items():
        m = re.match(r'^wf(\d+)(Am|Pm)?$', k)
        if m:
            key = (base + timedelta(days=int(m.group(1)))).strftime('%Y%m%d')
            part = (m.group(2) or 'd').lower()
            days.setdefault(key, {}).setdefault(part, [None, None, None])[0] = v
            continue
        m = re.match(r'^wh(\d+)([AB])(Am|Pm)?$', k)
        if m:
            key = (base + timedelta(days=int(m.group(1)))).strftime('%Y%m%d')
            part = (m.group(3) or 'd').lower()
            days.setdefault(key, {}).setdefault(part, [None, None, None])[1 if m.group(2) == 'A' else 2] = num(v)
    return {'tmFc': tm, 'days': dict(sorted(days.items()))}


def ta_reg(lat, lon, ok=None):
    best = None
    for code, name, la, lo in TA_REGS:
        if ok is not None and code not in ok:
            continue   # 중기 기온을 받은 도시 중에서만 고른다
        d = math.hypot((lat - la) * 111, (lon - lo) * 111 * math.cos(math.radians(la)))
        if d < 80 and (best is None or d < best[0]):
            best = (d, code)
    return best and best[1]


def fetch_midta(reg, now):
    """{'tmFc', 'days': {YYYYMMDD: [아침 최저, 낮 최고]}}"""
    tm = mid_tmfc(now)
    for _ in range(2):
        try:
            raw = get_json(MIDTA_URL, {'pageNo': 1, 'numOfRows': 10, 'dataType': 'JSON', 'regId': reg, 'tmFc': tm})
        except RuntimeError as e:
            note(f'중기 기온 {reg}: {str(e)[-120:]}', 'warning'); return None
        c, msg, items = unwrap(raw)
        if items:
            break
        note(f'중기 기온 {reg} {tm}: {c} {msg}', 'warning')
        tm = (datetime.strptime(tm, '%Y%m%d%H%M') - timedelta(hours=12)).strftime('%Y%m%d%H%M')
    else:
        return None
    base = datetime.strptime(tm[:8], '%Y%m%d')
    days = {}
    for k, v in items[0].items():
        m = re.match(r'^ta(Min|Max)(\d+)$', k)
        if not m:
            continue
        try:
            val = round(float(v))
        except (TypeError, ValueError):
            continue
        key = (base + timedelta(days=int(m.group(2)))).strftime('%Y%m%d')
        days.setdefault(key, [None, None])[0 if m.group(1) == 'Min' else 1] = val
    return {'tmFc': tm, 'days': dict(sorted(days.items()))}


def rain_days(fc, prev, now):
    """날마다 낮(6~18시)에 비가 있었는지 (1/0): 예보 칸이 남아 있으면 그 값, 칸이 없어진 지난날은 예전 기록 그대로 · 지난 8일 (앱의 '전날 비')"""
    days = {}
    for k, v in (fc or {}).items():
        try:
            h = int(k[8:10])
        except ValueError:
            continue
        if h < 6 or h > 18:
            continue
        o = days.setdefault(k[:8], [0, 0])
        o[0] += 1
        if len(v) > 4 and v[4] in (1, 2, 4):
            o[1] = 1
    today = now.strftime('%Y%m%d')
    out = {d: r for d, r in (prev or {}).items() if r in (0, 1)}
    for d, (n, r) in days.items():
        if d <= today and (r or n >= 4):
            out[d] = r
    keep = (now - timedelta(days=8)).strftime('%Y%m%d')
    return {d: out[d] for d in sorted(out) if d >= keep}


def pick_obs(obs_list, codes, now, key):
    """출항지(지점) 하나에 보여줄 수온을 고른다. 돌려주는 것: (수온 기록 또는 None, 기록용 한 줄)"""
    # 수온: 가까운 관측소부터, 12시간 안의 값이 있는 첫 곳.
    # 다만 평소 쓰던 관측소(목록에서 수온 기록이 있는 첫 곳)가 3시간 넘게 멈춰 있고 다음 관측소에 3시간 안의 값이 있으면 그 값을 쓰고,
    # 앱이 이유를 보여줄 수 있게 멈춘 관측소의 이름·마지막 시각·값을 'stale'로 함께 남긴다
    def age_of(o):
        return now - datetime.strptime(o['t'], '%Y-%m-%d %H:%M').replace(tzinfo=KST)
    cands = []   # (목록 순서, 관측소, 기록, 나이)
    usual = None
    for k, code in enumerate(obs_list):
        o = codes.get(code) or {}
        if o.get('wtem') is None or not o.get('t') or o.get('bad'):
            continue
        if usual is None:
            usual = (k, code, o)
        a = age_of(o)
        if a <= timedelta(hours=OBS_FRESH_H):
            cands.append((k, code, o, a))
    pick = cands[0] if cands else None
    if pick and pick[3] > timedelta(hours=OBS_STALE_H):
        fresher = next((c for c in cands[1:] if c[3] <= timedelta(hours=OBS_STALE_H)), None)
        if fresher:
            pick = fresher
    if pick:
        k, code, o, a = pick
        ob = {'code': code, 'name': o.get('name'), 'near': k > 0, 't': o['t'], 'wtem': o['wtem'], 'wtem24': o.get('wtem24')}
        if usual and usual[1] != code and age_of(usual[2]) > timedelta(hours=OBS_STALE_H):
            ob['stale'] = {'code': usual[1], 'name': usual[2].get('name'), 't': usual[2]['t'], 'wtem': usual[2]['wtem']}
        sv = ob.get('stale')
        return ob, f'{key} {o["wtem"]}℃({o.get("name")}{"·대체" if k else ""} {o["t"][11:]}{" · " + sv["name"] + " 멈춤 " + sv["t"][5:] if sv else ""})'
    if usual:   # 12시간 안의 값이 하나도 없으면: 마지막으로 잰 값을 'old'로 남겨 앱이 "언제부터 안 들어오는지" 말할 수 있게 (앱은 12시간 넘은 값을 수온으로 쓰지 않는다)
        k, code, o = usual
        return {'code': code, 'name': o.get('name'), 'near': k > 0, 't': o['t'], 'wtem': o['wtem'], 'old': True}, f'{key} 없음(마지막 {o["t"][5:]})'
    return None, f'{key} 없음'



def collect_codes(prev, now):
    """관측소 수온을 모두 받는다 (못 받은 곳은 지난 기록 유지). 돌려주는 것: (관측소별 기록, 연달아 응답 없던 수)"""
    # 수온: 관측소마다 한 번씩만 받는다 (여러 출항지가 같은 관측소를 함께 쓰므로)
    prev_codes = dict(prev.get('obs') or {})
    for pst in (prev.get('stations') or {}).values():   # 예전 형식(출항지마다 기록)에서 옮겨 오기
        o = pst.get('obs') or {}
        if o.get('code') and o.get('hist') and o['code'] not in prev_codes:
            prev_codes[o['code']] = {'hist': o['hist']}
    for code, pc in list(prev_codes.items()):   # 지난 기록에 섞인 센서 이상값(0.0 등)은 지운다
        pc = dict(pc); pc['hist'] = [h for h in (pc.get('hist') or []) if ok_temp(h[1])]
        if not ok_temp(pc.get('wtem')):
            pc.pop('wtem', None); pc.pop('t', None); pc.pop('wtem24', None)
        prev_codes[code] = pc
    codes, obs_timeouts = {}, 0
    for code in dict.fromkeys([c for cfg in STATIONS.values() for c in cfg['obs']] + EXTRA_OBS + [c for p in WX_POINTS.values() for c in p['obs']]):
        pc = prev_codes.get(code) or {}
        if obs_timeouts >= 3:   # 서버가 연달아 응답이 없으면 이번에는 건너뛰고 지난 기록을 유지
            if pc:
                codes[code] = pc
            continue
        o, why = fetch_obs(code, now, pc.get('hist'))
        obs_timeouts = obs_timeouts + 1 if why == 'timeout' else 0
        if o and (o.get('hist') or not pc):
            codes[code] = o
        elif pc:
            codes[code] = pc
        if code in codes and code in OBS_POS:
            codes[code]['pos'] = list(OBS_POS[code])
    # 센서 이상 거르기: 가까운 관측소들(150km 안)의 지금 값 가운데값과 너무 다르면 이번에는 쓰지 않는다
    def km2(a, b):
        return math.hypot((a[1] - b[1]) * math.cos(math.radians(36)), a[0] - b[0]) * 111.32
    for code, v in codes.items():
        if v.get('wtem') is None or code not in OBS_POS:
            continue
        nb = sorted(u['wtem'] for c2, u in codes.items() if c2 != code and u.get('wtem') is not None and c2 in OBS_POS and km2(OBS_POS[c2], OBS_POS[code]) <= OBS_NEAR_KM)
        if len(nb) >= 2:
            med = nb[len(nb) // 2]
            if abs(v['wtem'] - med) > OBS_FAR_C:
                note(f'수온 {code}({v.get("name")}): {v["wtem"]}℃ — 가까운 곳({med}℃)과 너무 달라 센서 이상으로 보고 뺌', 'warning')
                v['bad'] = True
    return codes, obs_timeouts


def main():
    if not KEY:
        sys.exit('DATA_GO_KR_KEY 비밀값이 없어요')
    now = datetime.now(KST)
    try:
        prev = json.load(open(OUT))
    except Exception:
        prev = {}
    base = kma_base(now)
    log(f'기준 시각 {now:%Y-%m-%d %H:%M} KST, 기상청 발표 {base[0]} {base[1]}')
    out = {'generated': now.isoformat(timespec='minutes'), 'fcAt': now.isoformat(timespec='minutes'), 'stations': {}}
    codes, obs_timeouts = collect_codes(prev, now)
    out['obs'] = codes
    cache = {}
    ok_f = ok_o = 0
    wt = []
    mids = {}
    for reg in sorted({c['mid'] for c in STATIONS.values()} | {p['mid'] for p in WX_POINTS.values()}):
        m = fetch_mid(reg, now)
        if m:
            mids[reg] = m
            note(f'중기 해상예보 {reg}: {m["tmFc"]} 발표, {len(m["days"])}일')
        elif (prev.get('mid') or {}).get(reg):
            mids[reg] = prev['mid'][reg]   # 못 받으면 지난 것 유지
    out['mid'] = mids
    mtas = {}
    for code, name, la, lo in TA_REGS:
        m = fetch_midta(code, now)
        if m and m['days']:
            mtas[code] = m
            note(f'중기 기온 {name}({code}): {m["tmFc"]} 발표, {len(m["days"])}일')
        elif (prev.get('mta') or {}).get(code):
            mtas[code] = prev['mta'][code]
    out['mta'] = mtas
    def make_station(key, cfg, pst):
        nonlocal ok_f, ok_o
        st = {'fc': {}}
        got = None
        for lat, lon in cfg['sea']:
            g = to_grid(lat, lon)
            if g not in cache:
                try:
                    used, items = fetch_fcst(g[0], g[1], base)
                    cache[g] = (used, pack_fcst(items))
                except RuntimeError as e:
                    note(f'{key} 예보 오류 {str(e)[:200]}', 'warning'); cache[g] = (None, {})
            used, fc = cache[g]
            if fc and any(v[2] is not None for v in fc.values()):
                got = (g, used, fc); break
            if fc and not got:
                got = (g, used, fc)   # 파고가 없어도 바람이라도
        if got:
            g, used, fc = got
            # 오늘 지나간 시간은 예전 자료를 남겨 둔다 (새 예보에는 없으므로)
            keep_from = (now - timedelta(hours=30)).strftime('%Y%m%d%H')
            merged = {k: v for k, v in (pst.get('fc') or {}).items() if k >= keep_from}
            merged.update(fc)
            st['fc'] = dict(sorted(merged.items()))
            st['grid'] = list(g); st['base'] = ' '.join(used) if used else None
            ok_f += 1
            log(f'{key}: 격자 {g}, 예보 {len(fc)}시간, 파고 {"있음" if any(v[2] is not None for v in fc.values()) else "없음"}')
        else:
            st['fc'] = pst.get('fc') or {}
            note(f'{key}: 예보 못 받음 (이전 자료 유지)', 'warning')
        ob, line = pick_obs(cfg['obs'], codes, now, key)
        if ob:
            st['obs'] = ob
            ok_o += 0 if ob.get('old') else 1
        wt.append(line)
        st['rain'] = rain_days(st.get('fc'), pst.get('rain'), now)
        st['mid'] = cfg['mid']
        pos = cfg.get('pos') or (cfg.get('sea') or [None])[0]
        if pos:
            ta = ta_reg(pos[0], pos[1], mtas)
            if ta:
                st['ta'] = ta
        return st
    # 앞바다 예보 격자는 미리 한꺼번에 (여러 곳이 같은 격자를 쓴다)
    allsea = [g for cfg in STATIONS.values() for g in cfg['sea']] + [tuple(g) for p in WX_POINTS.values() for g in p['sea']]
    need = list(dict.fromkeys(to_grid(la, lo) for la, lo in allsea))
    def pre(g):
        try:
            used, items = fetch_fcst(g[0], g[1], base)
            return g, (used, pack_fcst(items))
        except RuntimeError as e:
            return g, (None, {})
    with ThreadPoolExecutor(4) as ex:
        for g, r in ex.map(pre, need):
            cache[g] = r
    log(f'앞바다 예보 격자 {len(need)}곳 받음 ({sum(1 for g in need if cache[g][1])}곳 자료 있음)')
    for key, cfg in STATIONS.items():
        st = make_station(key, cfg, (prev.get('stations') or {}).get(key) or {})
        st['pos'] = list(BASE_POS[key])
        out['stations'][key] = st
    # 해안 예보 지점: 지점마다 파일 하나 (data/wx/<지점>.json)
    wdir = os.path.join(os.path.dirname(os.path.abspath(OUT)), 'wx'); os.makedirs(wdir, exist_ok=True)
    n0f, n0o = ok_f, ok_o
    out['pts'] = {}
    for key, cfg in WX_POINTS.items():
        try:
            pst = json.load(open(os.path.join(wdir, key + '.json')))
        except Exception:
            pst = {}
        st = make_station(key, {**cfg, 'sea': [tuple(g) for g in cfg['sea']]}, pst)
        st.update({'generated': now.isoformat(timespec='minutes'), 'name': cfg['name'], 'pos': cfg['pos']})
        with open(os.path.join(wdir, key + '.json'), 'w') as fp:
            json.dump(st, fp, ensure_ascii=False, separators=(',', ':'))
        out['pts'][key] = [cfg['name'], cfg['pos'][0], cfg['pos'][1]]
    note(f'해안 예보 지점 {len(WX_POINTS)}곳: 예보 {ok_f - n0f}곳, 수온 {ok_o - n0o}곳')
    wt = wt[:len(STATIONS)]
    if ok_f == 0 and ok_o == 0:
        sys.exit('예보·관측을 하나도 받지 못했어요')
    os.makedirs(os.path.dirname(os.path.abspath(OUT)), exist_ok=True)
    with open(OUT, 'w') as fp:
        json.dump(out, fp, ensure_ascii=False, separators=(',', ':'))
    note('수온: ' + ', '.join(wt))
    for cf, name, roms in ((SEA_CELLS, 'seagrid.json', True), (SEA_CELLS_S, 'seagrid-s.json', False)):
        try:
            sea_grid(now, base, cache, os.path.join(os.path.dirname(os.path.abspath(OUT)), name), cf, roms)
        except Exception as e:   # 지도용 격자는 없어도 앱은 돈다
            note(f'앞바다 격자 예보 실패({name}): {type(e).__name__} {str(e)[:160]}', 'warning')
    note(f'저장: 예보 {ok_f}/{len(STATIONS) + len(WX_POINTS)}곳, 수온 {ok_o}/{len(STATIONS) + len(WX_POINTS)}곳' + ('' if obs_timeouts < 3 else ' (해양조사원 서버 응답 없음 → 수온은 다음 실행에 다시)'))


def fetch_roms(la, lo):
    """격자 칸 가운데에서 가장 가까운 ROMS 점의 시간별 [시각 'YYYYMMDDHH', 흐름 방향(도, 흘러가는 쪽), 세기(cm/s), 수온(℃)]"""
    for r in (0.016, 0.03):
        box = {'ymin': round(la - r, 4), 'ymax': round(la + r, 4), 'xmin': round(lo - r * 1.15, 4), 'xmax': round(lo + r * 1.15, 4)}
        raw = get_json(ROMS_URL, {'type': 'json', 'pageNo': 1, 'numOfRows': 100, **box}, tries=3, timeout=40)
        code, msg, items = unwrap(raw)
        if items:
            break
    if not items:
        return None
    total = int(((raw.get('body') or {}).get('totalCount')) or len(items))
    rows = list(items); pg = 1
    while len(rows) < total and pg < 60:
        pg += 1
        rows += unwrap(get_json(ROMS_URL, {'type': 'json', 'pageNo': pg, 'numOfRows': 100, **box}, tries=3, timeout=40))[2]
    pts = {}
    for x in rows:
        try:
            pts.setdefault((float(x['lat']), float(x['lot'])), []).append(x)
        except (KeyError, TypeError, ValueError):
            pass
    if not pts:
        return None
    near = min(pts, key=lambda q: (q[0] - la) ** 2 + ((q[1] - lo) * 0.8) ** 2)
    out = {}
    for x in pts[near]:
        try:
            k = str(x['predcDt']).replace('-', '').replace(' ', '')[:10]
            out[k] = (float(x['crdir']), float(x['crsp']) * 100, float(x['wtem']))
        except (KeyError, TypeError, ValueError):
            pass
    return out


def sea_grid(now, base, cache, path, cells_file=SEA_CELLS, roms=True):
    """지도 화면용: 바다 격자(약 10km 간격)마다 시간별 기상청 풍속·풍향·파고와 ROMS 흐름·수온.
    {generated, t0: 'YYYYMMDDHH'(첫 시각), rr: ROMS 예측 시작, rf: ROMS 받은 때,
     c: [[위도, 경도, [풍속…], [풍향/10…], [파고…], [흐름방향/5…], [흐름세기 cm/s…], [수온×10…]], …]}"""
    cells = json.load(open(cells_file))
    try:
        prev = json.load(open(path))
    except Exception:
        prev = {}
    t0 = (now - timedelta(hours=6)).strftime('%Y%m%d%H')
    hours = [(datetime.strptime(t0, '%Y%m%d%H') + timedelta(hours=i)).strftime('%Y%m%d%H') for i in range(SEA_HOURS)]
    # 지난 파일의 값은 시각 이름으로 다시 맞춰 둔다 (이번에 못 받은 격자·지나간 시각용)
    old = {}
    if prev.get('t0') and prev.get('c'):
        p0 = datetime.strptime(prev['t0'], '%Y%m%d%H')
        for row in prev['c']:
            key = (row[0], row[1]); row = row + [[None] * len(row[2])] * (8 - len(row))
            old[key] = {(p0 + timedelta(hours=i)).strftime('%Y%m%d%H'): tuple(row[j][i] for j in range(2, 8)) for i in range(len(row[2]))}
    # ROMS: 지난번에 받은 지 ROMS_EVERY_H 시간이 지났거나 없으면 다시
    rf = prev.get('rf')
    want_roms = roms and (not rf or (now - datetime.fromisoformat(rf)).total_seconds() > ROMS_EVERY_H * 3600)
    def one(cell):
        x, y, la, lo = cell
        fc = cache[(x, y)][1] if (x, y) in cache else None
        if fc is None:
            try:
                used, items = fetch_fcst(x, y, base)
                fc = pack_fcst(items)
            except RuntimeError:
                fc = {}
        ro = None
        if want_roms:
            try:
                ro = fetch_roms(la, lo)
            except RuntimeError:
                ro = None
        return cell, fc, ro
    with ThreadPoolExecutor(4) as ex:
        got = list(ex.map(one, cells))
    rows, ok, rok, rr = [], 0, 0, prev.get('rr')
    for (x, y, la, lo), fc, ro in got:
        if fc:
            ok += 1
        if ro:
            rok += 1; rr = min(ro) if not rr or min(ro) > rr else rr
        o = old.get((la, lo), {})
        cols = [[] for _ in range(6)]
        for h in hours:
            v = fc.get(h); oh = o.get(h) or (None,) * 6
            if v:
                w3 = (v[0], None if v[1] is None else round(v[1] / 10), v[2])
            else:
                w3 = oh[:3]
            r = ro.get(h) if ro else None
            r3 = (round(r[0] / 5) % 72, round(r[1]), round(r[2] * 10)) if r else oh[3:]
            for j, val in enumerate(w3 + tuple(r3)):
                cols[j].append(val)
        if any(w is not None for w in cols[0]) or any(w is not None for w in cols[4]):
            rows.append([la, lo] + (cols if roms else cols[:3]))   # ROMS를 안 받는 격자는 바람·파도 칸만
    if not ok and not rok and prev:
        note('앞바다 격자 예보: 하나도 못 받아 지난 자료 유지', 'warning')
        return
    out = {'generated': now.isoformat(timespec='minutes'), 't0': t0, 'c': rows}
    if want_roms and rok:
        out['rf'] = now.isoformat(timespec='minutes')
    elif rf:
        out['rf'] = rf
    if rr:
        out['rr'] = rr
    with open(path, 'w') as fp:
        json.dump(out, fp, ensure_ascii=False, separators=(',', ':'))
    note(f'앞바다 격자 예보: {ok}/{len(cells)}곳 받음' + (f', ROMS 흐름·수온 {rok}/{len(cells)}곳' if want_roms else ', ROMS는 지난 것 유지'))


def obs_only():
    """수온만 새로 받아 지금 weather.json·data/wx/*.json 의 수온 칸만 바꾼다 (예보는 그대로).
    예보가 3시간 반 넘게 묵었으면(예약 실행이 건너뛰어졌을 때) 예보까지 모두 다시 받는다."""
    if not KEY:
        sys.exit('DATA_GO_KR_KEY 비밀값이 없어요')
    now = datetime.now(KST)
    try:
        prev = json.load(open(OUT))
    except Exception:
        prev = {}
    try:
        fc_age = now - datetime.fromisoformat(prev.get('fcAt') or prev['generated'])
    except Exception:
        fc_age = timedelta(days=1)
    if not prev.get('stations') or fc_age > timedelta(hours=3, minutes=30):
        note(f'예보가 {fc_age} 묵어서 이번에는 예보까지 모두 받아요')
        return main()
    if '--if-stale' in sys.argv:   # 바깥 알람과 GitHub 예약 실행이 겹치면 먼저 돈 쪽만 받는다
        try:
            age = now - datetime.fromisoformat(prev['generated'])
            if age < timedelta(minutes=40):
                note(f'수온은 {int(age.total_seconds() // 60)}분 전에 이미 받았어요 → 건너뜀')
                return
        except (KeyError, ValueError):
            pass
    codes, obs_timeouts = collect_codes(prev, now)
    out = dict(prev)
    out['generated'] = now.isoformat(timespec='minutes')
    out['fcAt'] = prev.get('fcAt') or prev['generated']
    out['obs'] = codes
    wt = []
    for key, cfg in STATIONS.items():
        st = out['stations'].get(key)
        if st is None:
            continue
        ob, line = pick_obs(cfg['obs'], codes, now, key)
        if ob:
            st['obs'] = ob
        else:
            st.pop('obs', None)
        wt.append(line)
    wdir = os.path.join(os.path.dirname(os.path.abspath(OUT)), 'wx')
    n = 0
    for key, cfg in WX_POINTS.items():
        f = os.path.join(wdir, key + '.json')
        try:
            pst = json.load(open(f))
        except Exception:
            continue
        ob, _ = pick_obs(cfg['obs'], codes, now, key)
        if ob:
            pst['obs'] = ob; n += 1
        else:
            pst.pop('obs', None)
        pst['generated'] = out['generated']
        with open(f, 'w') as fp:
            json.dump(pst, fp, ensure_ascii=False, separators=(',', ':'))
    with open(OUT, 'w') as fp:
        json.dump(out, fp, ensure_ascii=False, separators=(',', ':'))
    note('수온만 갱신: ' + ', '.join(wt) + f' · 해안 지점 {n}/{len(WX_POINTS)}곳' + ('' if obs_timeouts < 3 else ' (해양조사원 서버 응답 없음 → 다음 실행에 다시)'))


def diag():
    now = datetime.now(KST); d, t = kma_base(now)
    td = now.strftime('%Y%m%d')
    tests = [(f'수온 {c}', OBS_URL, {'type': 'json', 'obsCode': c, 'reqDate': td, 'min': 60, 'pageNo': 1, 'numOfRows': 30})
             for c in dict.fromkeys(c for cfg in STATIONS.values() for c in cfg['obs'])]
    for name, url, params in tests:
        t0 = time.time()
        q = urllib.parse.urlencode(params, safe='')
        try:
            with urllib.request.urlopen(f'{url}?serviceKey={KEY}&{q}', timeout=15) as r:
                body = r.read().decode('utf-8', 'replace')
            try:
                js = json.loads(body); its = js['body']['items']['item']; its = its if isinstance(its, list) else [its]
                ws = [x for x in its if x.get('wtem') is not None]
                note(f'{name}: {js["header"]["resultCode"]} {len(its)}건 ({its[0].get("obsvtrNm")}), 최신 {its[0].get("obsrvnDt")}, 수온 있는 최신 {ws[0].get("obsrvnDt") + " " + str(ws[0].get("wtem")) if ws else "없음"}')
            except Exception:
                note(f'{name}: HTTP {r.status} {time.time() - t0:.1f}s :: {re.sub(r"\s+", " ", body)[:300].replace(KEY, "***")}')
        except Exception as e:
            note(f'{name}: 실패 {time.time() - t0:.1f}s :: {type(e).__name__} {str(e)[:200].replace(KEY, "***")}', 'warning')


if __name__ == '__main__':
    if '--diag' in sys.argv:
        diag()
    elif '--obs-only' in sys.argv:
        obs_only()
    else:
        if '--if-stale' in sys.argv:   # 같은 예보 시각에 이미 다 받았으면 건너뛴다
            try:
                _p = json.load(open(OUT))
                _age = datetime.now(KST) - datetime.fromisoformat(_p.get('fcAt') or _p['generated'])
                if _age < timedelta(minutes=50):
                    note(f'예보·수온은 {int(_age.total_seconds() // 60)}분 전에 이미 받았어요 → 건너뜀')
                    sys.exit(0)
            except (OSError, KeyError, ValueError):
                pass
        main()
