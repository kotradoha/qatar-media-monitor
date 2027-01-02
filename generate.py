#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
카타르·중동 정세 언론 모니터링 (대사관/공관용, 무료·완전자동)
- 갱신 주기(직전 갱신 → 이번 갱신) '창(window)' 안 기사만 수집
- (무료 Gemini) 창 내 기사를 '사안(issue)'별로 자동 묶어: 왼쪽=요약, 오른쪽=관련 기사(카타르/해외/국내)
  * 사안 묶기 실패 시 → '전체 요약 → 기사 나열' 자동 폴백
- 아래에 전체 기사 목록(카타르 필수 / 중동 정세 해외·국내) + 관심 매체 링크
- GitHub Actions가 하루 2회(카타르시간 07:00 / 15:30) 실행 → 커밋/게시 → 공개 URL 자동 갱신

환경변수 GEMINI_API_KEY 필요(무료). 없거나 한도 초과(429) 시 요약만 빠지고 나머지는 정상.
"""

import os
import re
import json
import html
import time
import socket
import ssl
import calendar
import urllib.request
from urllib.parse import urljoin
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta

# 네트워크 무한 대기 방지: 어떤 소켓 작업도 이 시간을 넘기면 예외 발생(피드/LLM 호출이 걸려도 빌드가 멈추지 않도록).
socket.setdefaulttimeout(90)
FEED_TIMEOUT = 20   # RSS 피드는 응답이 빠르므로 더 짧게 제한

try:
    import feedparser
except ImportError:
    raise SystemExit("feedparser가 필요합니다: pip install feedparser")

# ───────────────────────── CONFIG ─────────────────────────
TITLE = "🇶🇦 카타르·중동 정세 언론 모니터링"
SUBTITLE = ("매일 오전 7:00·오후 3:30(카타르 시간) 자동 갱신 · 카타르·한국·해외 언론 및 국내외 연구기관 보고서 모니터링 · "
            "AI 사안별 요약과 관련 기사 원문 링크 제공")

Q_QATAR_EN = ["Qatar Iran", "Qatar Doha", "Al Udeid", "Ras Laffan Qatar", "Qatar security",
              "QatarEnergy LNG", "Qatar mediation Gaza", "Qatar Airways", "Qatar Emir diplomacy",
              "Qatar attack strike", "Al Udeid base attack", "Qatar airspace missile drone",
              # 카타르 정부의 전쟁 관련 공식 발표·성명·지침 조준
              "Qatar foreign ministry statement Iran", "Qatar Amir statement war",
              "Qatar condemns Iran Israel", "Qatar cabinet Iran war", "QatarEnergy statement force majeure",
              "Qatar government advisory Iran", "Qatar MOFA Iran strike",
              # 카타르 정부 '직접 동향' 영문 커버리지 강화 — 이란 전쟁에 국한하지 않고 정세 관련 외교·중재·성명 전 범위 조준
              #   (아랍어 QNA만 잡히고 영문판이 누락되던 문제 보완: 통신사·QNA English·Gulf Times 등 영문 보도 확보)
              "Qatar Prime Minister statement", "Qatar Foreign Minister statement", "Qatar Emir call phone",
              "Qatar mediation Gaza ceasefire", "Qatar hostage prisoner mediation", "Qatar condemns Israel",
              "Qatar welcomes ceasefire", "Qatar calls for de-escalation", "Qatar foreign ministry Gaza statement",
              "Qatar Amir Doha diplomacy talks", "Qatar QNA official statement", "Qatar GCC Arab League joint statement"]
Q_QATAR_KO = ["카타르", "카타르 이란", "카타르 도하", "알우데이드", "카타르 미사일", "카타르 정세", "카타르 교민", "카타르 대사관",
              "카타르 피격", "카타르 공격", "카타르 영공",
              # 카타르 정부 공식 동향(전쟁 관련) 조준
              "카타르 외교부 성명", "카타르 정부 성명 이란", "카타르 국왕 이란", "카타르에너지 성명", "카타르 규탄 이란"]
Q_MIDEAST_EN = ["Middle East Iran Israel", "US Iran strikes", "Strait of Hormuz", "Gulf tensions",
                "Iran Israel war", "Gaza ceasefire", "oil price Middle East", "Red Sea shipping",
                "Iran nuclear talks", "Houthi Red Sea attack", "OPEC oil output", "Israel Iran strike",
                "Hormuz tanker", "Hamas disarm Gaza", "Trump Truth Social Iran", "Trump Truth Social strike Middle East",
                # 아랍·GCC 국가 간 공동성명·정상회의·외교장관 회의 조준
                "GCC summit Iran war", "Gulf Cooperation Council statement Iran", "GCC foreign ministers meeting",
                "Arab League statement Iran Israel", "Arab summit Iran war", "GCC joint statement",
                # CNN이 site:/RSS로 잘 안 잡혀 토픽 쿼리로 보강
                "CNN Iran war", "CNN Israel Iran strike", "CNN Qatar Gulf Middle East", "CNN Hormuz oil Iran"]
Q_MIDEAST_KO = ["중동 정세", "이란 이스라엘", "호르무즈", "걸프 긴장", "이란 미국", "가자 휴전", "국제유가 중동", "트럼프 트루스소셜",
                # 아랍·GCC 공동성명·회의
                "걸프협력회의 성명", "GCC 정상회의", "아랍연맹 성명", "걸프 국가 공동성명", "아랍 정상회의 이란"]
# 네이버 뉴스에서 '카타르'·'중동' 검색 시 노출되는 기사 포함(구글뉴스 site:로 네이버 뉴스 도메인 조준)
Q_NAVER_KO = ["카타르", "중동"]
NAVER_NEWS_DOMAINS = ["n.news.naver.com", "news.naver.com"]
# ── 하단 '링크모음'의 전(全) 언론매체를 매 회차 site: 조준으로 직접 모니터링(내부보고: 링크의 모든 매체 상시 모니터링) ──
# 카타르 현지: Qatar/Middle East 주제와 무관하게도 현지 보도를 폭넓게 확보(관련성 필터가 비관련 제거) → 바로 site:
QATAR_LOCAL_SITES = ["gulf-times.com", "thepeninsulaqatar.com", "dohanews.co",
                     "qatar-tribune.com", "lusailnews.qa", "qna.org.qa", "aljazeera.com"]
# 카타르 정부 '직접 동향' 영문 커버리지 전용 — 현지 영문 1차매체를 '정부 주체·행위' 키워드로 직접 조준.
#   바로 위 QATAR_LOCAL_SITES의 bare site: 쿼리는 결과 상한(약 100건)에 스포츠·경제 잡뉴스가 섞여 정부 성명이 밀릴 수 있어,
#   정부 성명·중재·통화·회담 영문 기사가 창(window) 안에서 확실히 잡히도록 별도 조준 쿼리를 추가한다.
QATAR_GOV_EN_SITES = ["qna.org.qa", "gulf-times.com", "thepeninsulaqatar.com", "qatar-tribune.com"]
# 기존 MEDIA_TOPIC와 동일하게 괄호+OR '단일 토큰' 방식(큰따옴표 미사용 → gnews_url 공백치환에도 URL 안전).
# minister/ministry = 총리·외교장관·외교부, diwan = 아미리 디완(에미르실) 커버.
QATAR_GOV_QUERY_EN = ("(Amir OR Emir OR minister OR ministry OR MOFA OR diwan OR mediation OR "
                      "statement OR condemns OR welcomes OR ceasefire OR Gaza OR Iran)")
# 이란·역내 + 해외(미국·유럽 등) 매체 — 전 세계 보도를 다루므로 '중동 주제'로 조준
FOREIGN_MEDIA_SITES = [
    # 이란·역내(국영·안보·주요 매체 — 당사국 1차 발표 직접 수집)
    "tehrantimes.com", "presstv.ir", "irna.ir", "en.irna.ir", "iranintl.com", "english.alarabiya.net",
    "tasnimnews.com", "en.mehrnews.com", "farsnews.ir",
    "en.isna.ir", "nournews.ir", "iribnews.ir", "irandaily.ir", "iranpress.com", "defapress.ir",
    # 해외(미국·유럽 등)
    "cnn.com", "edition.cnn.com", "reuters.com", "bbc.com", "apnews.com", "theguardian.com", "nytimes.com",
    "bloomberg.com", "wsj.com", "ft.com", "washingtonpost.com", "economist.com",
    "axios.com", "politico.com", "cnbc.com", "al-monitor.com", "middleeasteye.net",
    "timesofisrael.com", "aa.com.tr",
    # 필수 보강 — 걸프 영문 정론지·역내·유럽·전문(분류엔 있으나 수집 조준이 빠져 있던 곳)
    "thenationalnews.com", "arabnews.com", "gulfnews.com", "khaleejtimes.com",
    "middleeastmonitor.com", "jpost.com", "france24.com", "dw.com", "npr.org", "amwaj.media",
]
# 국내(한국) 종합·방송·경제지 — 국문 '중동 주제'로 조준
KOREA_MEDIA_SITES = [
    "yna.co.kr", "ytn.co.kr", "kbs.co.kr", "imbc.com", "sbs.co.kr", "jtbc.co.kr", "nocutnews.co.kr",
    "chosun.com", "joongang.co.kr", "donga.com", "hani.co.kr", "khan.co.kr",
    "mk.co.kr", "hankyung.com", "fnnews.com", "sedaily.com", "edaily.co.kr",
    # 필수 보강 — 중동·전쟁 보도가 잦은 국내 통신·종합·경제지(관련 링크 국문 커버리지 강화)
    "newsis.com", "news1.kr", "hankookilbo.com", "heraldcorp.com", "mt.co.kr",
    "ajunews.com", "etoday.co.kr", "ohmynews.com", "seoul.co.kr",
]
MEDIA_TOPIC = "(Qatar OR Iran OR Israel OR Gaza OR Hormuz OR Gulf)"
MEDIA_TOPIC_KO = "(카타르 OR 중동 OR 이란 OR 이스라엘 OR 호르무즈 OR 걸프 OR 가자)"
# 네이티브 원문(아랍어=카타르 현지·중동, 페르시아어=이란 당사국) 조준 — 각 언어판이 자기 언어 1차 소스를 갖도록.
# 구글뉴스 로케일(hl=ar/fa)로 안정적으로 수집(개별 매체 RSS 불안정 회피).
Q_QATAR_AR = ["قطر", "قطر إيران", "الدوحة", "العديد قطر"]
Q_MIDEAST_AR = ["إيران إسرائيل", "مضيق هرمز", "غزة", "الخليج إيران", "الشرق الأوسط"]
Q_IRAN_FA = ["تنگه هرمز", "ایران آمریکا", "پهپاد آمریکایی", "سپاه خلیج فارس", "ایران اسرائیل"]
AR_LOCAL_SITES = ["aljazeera.net", "al-sharq.com", "raya.com", "lusailnews.net"]   # 카타르·아랍 현지 아랍어 원문
FA_IRAN_SITES = ["farsnews.ir", "tasnimnews.com", "irna.ir", "isna.ir", "mehrnews.com"]   # 이란 당사국 페르시아어 원문
# 연구기관·에너지 기관의 중동·유가·카타르 분석/보고서 수집용 쿼리(뜨면 최상단 강조)
Q_REPORTS_KO = ["대외경제정책연구원 중동", "에너지경제연구원 유가", "국제금융센터 중동", "KDI 중동",
                "가스공사 카타르 LNG", "중동 정세 보고서", "중동 리스크 이슈분석", "호르무즈 해협 분석",
                "현대경제연구원 중동", "삼성글로벌리서치 중동 유가", "산업연구원 중동", "중동 리스크 보고서",
                # 한국 기관 보고서 수집 강화(기관명+주제)
                "대외경제정책연구원 유가 전망", "에너지경제연구원 중동 정세", "KDI 국제유가",
                "국제금융센터 중동 리스크", "한국무역협회 중동", "KOTRA 카타르", "코트라 중동 에너지",
                "석유공사 국제유가 전망", "산업연구원 에너지 안보", "국립외교원 중동", "아산정책연구원 중동",
                "세종연구소 중동", "자본시장연구원 유가", "삼정KPMG 에너지", "딜로이트 중동 전망",
                "한국은행 중동 국제유가", "삼일PwC 에너지 공급망", "맥킨지 중동 에너지",
                "BCG 공급망 리스크 중동", "커니 공급망 전망",
                # 필수 보강(안보·해운·금융·경제 — 정세와 그 경제·물류 여파)
                "한국해양수산개발원 호르무즈 해운", "KMI 중동 물류", "한국국방연구원 중동 이란",
                "KIDA 호르무즈", "국가안보전략연구원 중동", "INSS 이란", "한국금융연구원 국제유가",
                "한국경제연구원 중동 리스크", "포스코경영연구원 유가 공급망"]
# 해외 연구기관·국제기구 리포트 수집용(영문)
Q_REPORTS_EN = ["IISS Middle East report", "Chatham House Gulf Iran", "CSIS Middle East analysis",
                "Crisis Group Iran Gulf", "IEA oil market report Middle East", "OPEC monthly oil report",
                "Brookings Middle East Iran", "Carnegie Middle East analysis", "Eurasia Group Middle East risk",
                "Strait of Hormuz shipping analysis report", "World Bank Middle East economic outlook",
                "Economist Intelligence Iran Gulf", "Foreign Affairs Iran Middle East",
                "Oxford Economics oil Middle East outlook", "Middle East Council Qatar analysis",
                "Doha Institute Gulf study",
                # 에너지 전문·걸프 싱크탱크·신용평가(추가)
                "Baker Institute Qatar LNG energy", "Oxford Institute Energy Studies Gulf gas",
                "GECF gas market Qatar report", "IEEFA Middle East energy crisis",
                "AGSIW Gulf Qatar analysis", "Washington Institute Iran Gulf policy",
                "Control Risks Middle East supply chain", "Fitch Moody's Gulf sovereign Middle East",
                "Columbia energy policy Middle East oil", "Atlantic Council Gulf energy",
                # 필수 보강 — 이 전쟁의 핵심 분석처(안보·이란·걸프·해운·에너지흐름)
                "Institute for the Study of War Iran update", "ISW Iran campaign assessment",
                "Quincy Institute Iran Gulf", "Responsible Statecraft Iran",
                "CNAS Iran Middle East security", "Belfer Center Iran nuclear Gulf",
                "Gulf International Forum Qatar Iran", "TRENDS Research Abu Dhabi Gulf",
                "Rasanah Iranian studies Gulf", "Soufan Center Iran Middle East",
                "Institute of International Finance Gulf Middle East", "Bourse Bazaar Iran economy",
                "Kpler Hormuz crude oil flows", "Vortexa tanker Strait of Hormuz",
                "Energy Intelligence Gulf oil", "Amwaj media Iran Gulf analysis",
                "RAND Iran Gulf report", "Stratfor RANE Middle East"]

QATAR_KW = ["qatar", "doha", "al udeid", "al-udeid", "udeid", "ras laffan", "hamad",
            "카타르", "도하", "알우데이드", "라스라판", "하마드",
            "قطر", "الدوحة", "العديد", "دوحه"]   # 아랍어·페르시아어: 카타르/도하/알우데이드
MIDEAST_KW = ["iran", "iranian", "israel", "israeli", "gulf", "hormuz", "houthi", "yemen",
              "saudi", "bahrain", "kuwait", "oman", "uae", "emirates", "tehran", "gaza",
              "lebanon", "hezbollah", "idf", "middle east", "mena", "egypt", "red sea", "suez",
              "palestine", "palestinian", "lebanese",
              "이란", "이스라엘", "걸프", "호르무즈", "후티", "예멘", "사우디", "바레인",
              "쿠웨이트", "오만", "중동", "테헤란", "가자", "헤즈볼라", "이집트", "홍해", "수에즈",
              # 아랍어
              "إيران", "إسرائيل", "الخليج", "هرمز", "مضيق هرمز", "الحوثي", "اليمن", "السعودية",
              "غزة", "الشرق الأوسط", "حزب الله", "لبنان",
              # 페르시아어
              "ایران", "اسرائیل", "صهیونیستی", "خلیج فارس", "تنگه هرمز", "یمن", "عربستان", "غزه", "تهران"]

# 화석에너지·유가 관련(중동 정세 '에너지·유가·LNG' 부문) — 연구기관 발간물이 중동을 직접 언급 안 해도
# 유가·원유·LNG 등 에너지시장 분석이면 보고서 섹션 취지에 부합하므로 주제 통과에 포함.
# (재생에너지·원전·SMR 등 중동 무관 에너지는 제외하려 화석연료·유가 어휘로 한정)
ENERGY_KW = ["crude", "brent", "wti", "opec", "lng", "petroleum", "oil price", "oil demand",
             "oil market", "gas market", "natural gas", "pipeline", "refinery", "refining", "shale",
             "energy security", "energy market",
             "원유", "브렌트", "두바이유", "유가", "석유", "정유", "천연가스", "가스전", "가스시장",
             "송유관", "엘엔지", "셰일", "에너지 안보", "에너지시장", "에너지 시장",
             "석유수요", "원유수요", "석유 수요", "원유 수요", "석유공급", "원유공급",
             # 에너지 수급계획·전망(가스공사 장기 천연가스 수급계획 등 에너지 계획·전망 문서)
             "에너지 수급", "가스 수급", "원유 수급", "석유 수급", "천연가스 수급", "lng 수급",
             "수급계획", "수급 계획", "수급전망", "수급 전망", "에너지 전망", "에너지 정책"]

# 유가·에너지'시장' 분석을 시사하는 좁은 어휘 — 공기업(가스공사·석유공사·KOTRA 등)의 국내 운영·조달·PR
# 공지와 구분하기 위한 게이트. 사업 주체 소스에는 일반 에너지어(lng·천연가스 등)만으론 보고서로 인정하지
# 않고, 카타르·중동 관련성 '또는' 아래 시장분석 어휘가 있을 때만 인정한다. (바로 'oil price/원유시장' 등)
ENERGY_ANALYSIS_KW = ["국제유가", "유가", "원유", "브렌트", "두바이유", "석유수요", "원유수요",
                      "석유 수요", "원유 수요", "석유공급", "원유공급", "석유시장", "원유시장",
                      "crude", "brent", "wti", "opec", "oil price", "oil demand", "oil market",
                      "gas market", "에너지 안보", "energy security", "에너지시장", "에너지 시장",
                      "energy market"]

# 핵심(중요) 토픽 키워드 — 이 중 하나라도 걸리면 '중요 기사'로 보고 소형매체라도 무조건 유지.
# (넓게 잡아 '중요기사 누락' 위험을 피함. 매칭되면 유지되는 방향이라 오탐은 안전.)
CORE_KW = [
    "strike", "airstrike", "air strike", "missile", "drone", "attack", "clash", "warplane", "warship", "warfare",
    "killed", "casualt", "wounded", "bomb", "shelling", "explosion", "blast", "ceasefire", "cease-fire", "truce",
    "escalat", "retaliat", "offensive", "assault", "nuclear", "enrich", "uranium", "irgc", "revolutionary guard",
    "hormuz", "strait", "red sea", "suez", "blockade", "tanker", "vessel", "naval", "shipping",
    "crude", "brent", "opec", "lng", "oil price", "gas price", "pipeline", "energy security",
    "sanction", "evacuat", "airspace", "no-fly", "intercept", "patriot", "ballistic", "hostage",
    "al udeid", "al-udeid", "udeid", "doha", "qatar",
    "공습", "미사일", "드론", "공격", "타격", "교전", "전투기", "사망", "부상", "폭발", "폭격", "폭탄", "포격",
    "휴전", "확전", "보복", "공세", "급습", "핵시설", "핵협상", "핵프로그램", "우라늄", "농축", "혁명수비대",
    "호르무즈", "해협", "홍해", "수에즈", "봉쇄", "유조선", "선박", "군함", "함정",
    "원유", "브렌트", "유가", "천연가스", "가스전", "송유관", "엘엔지", "에너지 안보",
    "제재", "대피", "영공", "요격", "탄도", "알우데이드", "인질", "도하",
]

# 취합/비정식/해외발 소스 제외(정식 매체만) — 매체명 기준(구글뉴스 링크 자체는 유지)
BLOCK_SOURCES = ["vietnam", "nate", "네이트", "msn", "yahoo", "bing", "biztoc", "newsbreak",
                 "daum", "다음", "google news", "aggreg", "sina", "coincu", "opoyi", "the eastern herald"]

# 소스 '소재지' 분류 — 카타르 현지 매체(도하 소재/카타르 매체). 알자지라=도하 본사 → 카타르.
QATAR_SOURCES = ["qatar news agency", "qna", "gulf times", "gulf-times", "the peninsula",
                 "peninsula qatar", "peninsulaqatar", "qatar tribune", "qatar-tribune",
                 "doha news", "dohanews", "al jazeera", "aljazeera", "al-jazeera", "lusail",
                 # 아랍어 매체명 표기(구글뉴스 hl=ar 출처명 대응)
                 "الجزيرة", "الراية", "لوسيل", "al sharq", "al-sharq", "al raya", "al-raya"]
# 국내(한국) 매체
KOREA_SOURCES = [
    # 통신사·방송
    "yonhap", "연합", "뉴시스", "newsis", "뉴스1", "news1", "ytn", "kbs", "mbc", "sbs", "jtbc", "연합뉴스tv",
    "노컷", "nocut", "nocutnews",
    # 종합일간지
    "조선", "chosun", "중앙", "joongang", "joins", "동아", "donga",
    "한겨레", "hani", "경향", "khan", "kyunghyang",
    "서울신문", "seoul", "문화일보", "munhwa", "국민일보", "kmib", "세계일보", "segye", "한국일보", "hankookilbo",
    # 경제지
    "매일경제", "매경", "mk.co", "maeil", "한국경제", "hankyung",
    "파이낸셜뉴스", "파이낸셜", "fnnews", "이데일리", "edaily", "머니투데이", "mt.co", "moneytoday",
    "서울경제", "sedaily", "헤럴드경제", "heraldcorp", "아시아경제", "asiae",
]

# 분석·보고서(연구기관·에너지·국책연구원) — 출처가 이들이면 최상단 '분석·보고서' 섹션으로 강조
REPORT_HINTS = [
    # 국책·공공 연구기관
    "대외경제정책연구원", "kiep", "emerics", "이머릭스", "신흥지역정보", "한국개발연구원", "kdi", "에너지경제연구원", "keei",
    "국제금융센터", "kcif", "산업연구원", "kiet", "국립외교원", "ifans",
    "아산정책", "asan", "세종연구소", "sejong", "한국무역협회", "kita", "국제무역통상연구원",
    "가스공사", "kogas", "석유공사", "knoc",   # 수급계획·시장분석 등 발간(단, 아래 사내 행정·행사 뉴스는 제목필터로 제외). 오피넷=순수 시세라 제외
    "수출입은행", "koreaexim", "무역보험공사", "ksure", "kotra", "코트라",
    # 민간·금융 연구소
    "현대경제연구원", "hri", "삼성글로벌리서치", "삼성경제연구소", "seri",
    "lg경영연구원", "포스코경영연구원", "posri", "하나금융경영연구소", "하나금융연구소",
    "우리금융경영연구소", "국제금융", "자본시장연구원",
    # 해외 연구기관·국제기구·에너지
    "imf", "국제통화기금", "world bank", "세계은행", "oecd",
    "iea", "international energy agency", "국제에너지기구", "opec", "석유수출국기구",
    "eia", "energy information administration", "미 에너지정보청",
    "iiss", "chatham house", "채텀하우스", "csis", "전략국제문제연구소",
    "brookings", "브루킹스", "carnegie", "카네기", "atlantic council", "애틀랜틱카운슬",
    "rand", "랜드연구소", "crisis group", "국제위기그룹", "middle east institute",
    "council on foreign relations", "eurasia group", "유라시아그룹",
    "rystad", "wood mackenzie", "우드매켄지", "s&p global", "wilson center", "bruegel",
    # 해외 심층분석·경제전망 발간처
    "economist", "이코노미스트", "eiu", "economist intelligence",
    "foreign affairs", "foreign policy", "oxford economics", "capital economics",
    "peterson institute", "piie", "mckinsey global", "맥킨지",
    "rusi", "stratfor", "geopolitical futures", "ispi", "merics", "bruegel",
    # 글로벌 회계·컨설팅펌(심층 산업·에너지·지정학 보고서 발간)
    "kpmg", "삼정", "삼정회계", "pwc", "삼일회계", "삼일pwc", "pricewaterhouse",
    "deloitte", "딜로이트", "안진회계", "ernst & young", "ernst and young", "한영회계", "ey 한영",
    "bcg", "boston consulting", "bain & company", "베인앤컴퍼니", "accenture", "액센츄어",
    "oliver wyman", "올리버와이먼", "roland berger", "롤랜드버거",
    "kearney", "커니", "strategy&", "strategyand", "fti consulting", "control risks", "컨트롤 리스크",
    "verisk maplecroft", "maplecroft",
    "middle east council", "mecouncil", "gulf research", "걸프연구",
    "al jazeera centre for studies", "aljazeera centre", "doha institute", "브루킹스 도하",
    # 에너지 전문 연구·인텔리전스
    "baker institute", "베이커 연구소", "oxford institute for energy", "oxford energy", "옥스퍼드 에너지",
    "ieefa", "center on global energy policy", "columbia energy", "gecf", "gas exporting countries",
    "가스수출국포럼", "irena", "국제재생에너지", "argus media", "아거스", "icis", "energy aspects",
    # 걸프·중동 싱크탱크(추가)
    "arab gulf states institute", "agsiw", "washington institute", "워싱턴 근동",
    "european council on foreign relations", "ecfr", "emirates policy", "에미리트 정책",
    "lowy institute", "로위 연구소", "german marshall", "hudson institute", "허드슨 연구소",
    "foundation for defense of democracies", "clingendael", "ifri", "swp berlin",
    # 신용평가·거시
    "moody", "무디스", "fitch ratings", "fitch solutions", "피치", "bmi research",
    # 국제기구·기타(추가)
    "world trade organization", "세계무역기구", "unctad", "asian development bank", "아시아개발은행",
    "oxford business group",
    # 한국(추가)
    "한국은행", "bank of korea",
    # ── 필수 보강: 한국 안보·해운·금융·경제 ──
    "한국해양수산개발원", "kmi", "한국국방연구원", "kida", "국가안보전략연구원", "inss",
    "한국금융연구원", "kif", "한국경제연구원", "keri",
    # ── 필수 보강: 글로벌 안보·이란·걸프·해운/에너지흐름 인텔리전스 ──
    "institute for the study of war", "understanding war", "isw",
    "quincy institute", "responsible statecraft",
    "center for a new american security", "cnas", "belfer", "belfer center",
    "gulf international forum", "gulfif", "trends research", "trendsresearch",
    "rasanah", "soufan", "soufan center",
    "institute of international finance", "bourse & bazaar", "bourse and bazaar",
    "kpler", "vortexa", "energy intelligence", "amwaj",
]


# 이란·역내 매체(당사국 1차·정통 보도가 '이란' 칸에서 빠지지 않도록 국영·안보·주요 매체를 폭넓게 포함)
IRAN_SOURCES = ["tehran times", "press tv", "presstv", "irna", "mehr", "fars", "isna",
                "al-alam", "alalam", "iran international", "iranintl", "tasnim", "kayhan",
                # 군사·안보·국영 1차 소스(격추·교전·성명 등 당사국 발표가 여기서 나옴)
                "sepah news", "sepahnews", "nour news", "nournews", "irib", "iribnews",
                "defa press", "defapress", "iran daily", "irandaily", "ilna", "shargh",
                "etemad", "jam-e jam", "hamshahri", "young journalists club", "yjc",
                "khamenei", "president.ir", "iran press", "iranpress",
                # 페르시아어 매체명 표기(구글뉴스 hl=fa 출처명 대응)
                "فارس", "تسنیم", "ایرنا", "ایسنا", "پرس تی وی", "مهر نیوز"]

# 해외(미국·유럽·글로벌·역내 기타) 매체 — 제목이 한글이어도(한국어판·번역 제목) 국내가 아닌 '해외'로 분류.
# ※ 짧고 모호한 토큰(ap, rt, dw 단독 등)은 오탐 방지를 위해 쓰지 않고, 구별되는 문자열만 사용.
OVERSEAS_SOURCES = [
    "reuters", "associated press", "ap news", "apnews", "afp", "agence france",
    "bloomberg", "cnn", "bbc", "the guardian", "guardian", "washington post",
    "new york times", "nytimes", "wall street journal", "wsj", "financial times", "ft.com",
    "the economist", "economist", "cnbc", "npr", "politico", "axios", "forbes", "newsweek",
    "al arabiya", "al-arabiya", "alarabiya", "france 24", "france24", "deutsche welle", "dw.com",
    "미국의 소리", "voa korea", "voanews", "자유아시아방송", "rfa", "sputnik", "tass", "rt.com",
    "times of israel", "jerusalem post", "haaretz", "middle east eye", "middle east monitor",
    "the national", "gulf news", "khaleej times", "arab news", "anadolu", "aa.com",
    "news on air", "akashvani", "the hindu", "hindustan times", "times of india", "ndtv",
    "modern ghana", "indexbox", "south china morning post", "scmp", "nikkei", "the diplomat",
    "semafor", "cbs news", "cbsnews", "sbs news", "sbs world", "sbs.com.au", "abc news", "nbc news", "usa today", "al monitor",
    "al-monitor", "middle east institute", "amwaj", "the cradle", "responsible statecraft",
    # 인도·기타 해외 매체(한국 매체 'news1'과의 부분일치 오분류 방지 위해 명시)
    "news18", "network18", "cnn-news18", "firstpost", "wion", "the print", "theprint",
    "indian express", "indianexpress", "india today", "livemint", "moneycontrol", "opindia", "zee news",
]


def source_region(src, korean):
    low = (src or "").lower()
    if any(k in low for k in QATAR_SOURCES):
        return "qatar"
    if any(k in low for k in IRAN_SOURCES):
        return "iran"
    if any(k in low for k in OVERSEAS_SOURCES):   # 해외 매체는 한글 제목이어도 '해외'로(국내 오분류 방지)
        return "overseas"
    if any(k in low for k in KOREA_SOURCES):
        return "korea"
    if korean:                                    # 출처 미상 + 한글 제목이면 국내로 추정
        return "korea"
    return "overseas"

DIRECT_FEEDS = [
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
    ("BBC Middle East", "https://feeds.bbci.co.uk/news/world/middle_east/rss.xml"),
    # CNN: 전용 중동 피드(edition_meast)는 사실상 폐기 → World 피드로 확보(관련성 필터가 중동·카타르만 통과)
    ("CNN World", "http://rss.cnn.com/rss/cnn_world.rss"),
    ("CNN Middle East", "http://rss.cnn.com/rss/edition_meast.rss"),
    # Doha News: 인스타 중심이라 구글뉴스 색인이 약함 → 워드프레스 RSS로 직접 확보(누락 방지)
    ("Doha News", "https://dohanews.co/feed/"),
    ("Times of Israel", "https://www.timesofisrael.com/feed/"),
    # 이란·역내 1차 정보원 — 구글뉴스가 이란 국영매체를 잘 색인하지 않으므로 직접 RSS로 확보(누락 방지)
    ("Tehran Times", "https://www.tehrantimes.com/rss"),
    ("Press TV", "https://www.presstv.ir/rss.xml"),
    ("Mehr News", "https://en.mehrnews.com/rss"),
    ("IRNA", "https://en.irna.ir/rss"),
    ("Middle East Eye", "https://www.middleeasteye.net/rss"),
    # 국내 주요 매체 '국제' 섹션 직접 RSS — 구글뉴스 site: 색인·키워드 의존을 넘어 중동·전쟁 보도를
    #   누락 없이 확보(관련성 필터가 중동·카타르만 통과, 제목 dedup으로 구글뉴스 중복 제거).
    ("연합뉴스", "https://www.yna.co.kr/rss/international.xml"),
    ("매일경제", "https://www.mk.co.kr/rss/30300018/"),
    # ── 직접 RSS 확장 — 주요 매체 원문 URL을 '직접' 확보(구글뉴스 래퍼 대체). 위에서 맨 앞 처리되어
    #   dedup에서 원문 URL이 우선 채택됨. 잘못된 엔드포인트는 feedparser가 조용히 스킵(무해).
    ("The Guardian", "https://www.theguardian.com/world/middleeast/rss"),
    ("NPR", "https://feeds.npr.org/1004/rss.xml"),
    ("France 24", "https://www.france24.com/en/middle-east/rss"),
    ("DW", "https://rss.dw.com/rdf/rss-en-all"),
    ("Arab News", "https://www.arabnews.com/rss.xml"),
    ("Middle East Monitor", "https://www.middleeastmonitor.com/feed/"),
    ("The Jerusalem Post", "https://www.jpost.com/rss/rssfeedsmiddleeast.aspx"),
    ("The New Arab", "https://www.newarab.com/rss"),
    ("한겨레", "https://www.hani.co.kr/rss/international/"),
    ("경향신문", "https://www.khan.co.kr/rss/rssdata/kh_world.xml"),
    ("동아일보", "https://rss.donga.com/international.xml"),
    ("SBS 뉴스", "https://news.sbs.co.kr/news/SectionRssFeed.do?sectionId=08"),
    # 국내 주요지 직접 RSS 추가 보강(래퍼→원문 전환율 향상 · 커버리지 손실 없음 · 무해 스킵)
    ("조선일보", "https://www.chosun.com/arc/outboundfeeds/rss/category/international/?outputType=xml"),
    ("한국경제", "https://www.hankyung.com/feed/international"),
    ("서울신문", "https://www.seoul.co.kr/xml/rss/rss_international.xml"),
    ("국민일보", "https://www.kmib.co.kr/rss/data/kmibRssInter.xml"),
    ("세계일보", "https://www.segye.com/Articles/RSSList/segye_international.xml"),
    ("한국일보", "https://www.hankookilbo.com/rss/International"),
    ("뉴시스", "https://www.newsis.com/RSS/international.xml"),
]

QUICK_LINKS = {
    "🇶🇦 카타르 현지 매체": [("Qatar News Agency (QNA)", "https://www.qna.org.qa/en"),
        ("Al Jazeera", "https://www.aljazeera.com/news/"),
        ("Gulf Times", "https://www.gulf-times.com/"),
        ("The Peninsula", "https://thepeninsulaqatar.com/"),
        ("Qatar Tribune", "https://www.qatar-tribune.com/"),
        ("Doha News", "https://dohanews.co/"),
        ("Doha News 인스타그램 (@dohanews)", "https://www.instagram.com/dohanews/")],
    "🇮🇷 이란·역내 매체": [("Tehran Times", "https://www.tehrantimes.com/"),
        ("Press TV", "https://www.presstv.ir/"),
        ("IRNA (English)", "https://en.irna.ir/"),
        ("Tasnim News", "https://www.tasnimnews.com/en"),
        ("Mehr News", "https://en.mehrnews.com/"),
        ("Fars News", "https://www.farsnews.ir/en"),
        ("ISNA (English)", "https://en.isna.ir/"),
        ("Nour News", "https://nournews.ir/En"),
        ("Iran International", "https://www.iranintl.com/en"),
        ("Al Arabiya", "https://english.alarabiya.net/")],
    "🌐 해외(미국·유럽 등) 매체": [("CNN", "https://www.cnn.com/world"),
        ("Reuters — Middle East", "https://www.reuters.com/world/middle-east/"),
        ("BBC — Middle East", "https://www.bbc.com/news/world/middle_east"),
        ("AP — Middle East", "https://apnews.com/hub/middle-east"),
        ("The Guardian — ME", "https://www.theguardian.com/world/middleeast"),
        ("The New York Times — ME", "https://www.nytimes.com/section/world/middleeast"),
        ("Bloomberg", "https://www.bloomberg.com/middleeast"),
        ("The Wall Street Journal", "https://www.wsj.com/world/middle-east"),
        ("Financial Times", "https://www.ft.com/middle-east"),
        ("The Washington Post", "https://www.washingtonpost.com/world/middle-east/"),
        ("The Economist — ME·Africa", "https://www.economist.com/middle-east-and-africa"),
        ("Axios", "https://www.axios.com/world"),
        ("Politico", "https://www.politico.com/"),
        ("Al-Monitor", "https://www.al-monitor.com/"),
        ("Middle East Eye", "https://www.middleeasteye.net/"),
        ("The Times of Israel", "https://www.timesofisrael.com/"),
        ("Anadolu Agency", "https://www.aa.com.tr/en"),
        ("CNBC", "https://www.cnbc.com/world/")],
    "🇰🇷 국내 종합·방송": [("연합뉴스 국제", "https://www.yna.co.kr/international/all"),
        ("YTN", "https://www.ytn.co.kr/"), ("KBS", "https://news.kbs.co.kr/"),
        ("MBC", "https://imnews.imbc.com/"), ("SBS", "https://news.sbs.co.kr/"),
        ("JTBC", "https://news.jtbc.co.kr/"), ("CBS 노컷뉴스", "https://www.nocutnews.co.kr/"),
        ("조선일보", "https://www.chosun.com/"), ("중앙일보", "https://www.joongang.co.kr/"),
        ("동아일보", "https://www.donga.com/"), ("한겨레", "https://www.hani.co.kr/"),
        ("경향신문", "https://www.khan.co.kr/")],
    "🇰🇷 국내 경제지": [("매일경제", "https://www.mk.co.kr/"),
        ("한국경제", "https://www.hankyung.com/"),
        ("파이낸셜뉴스", "https://www.fnnews.com/"),
        ("서울경제", "https://www.sedaily.com/"),
        ("이데일리", "https://www.edaily.co.kr/")],
    "🏛️ 카타르 정부": [("외교부 (MOFA)", "https://mofa.gov.qa/en"),
        ("내무부 (MOI)", "https://www.moi.gov.qa/"),
        ("내무부 공식 X — 보안·긴급 공지", "https://x.com/MOI_QatarEn"),
        ("국방부 (MOD)", "https://www.mod.gov.qa/"),
        ("카타르에너지 (QatarEnergy)", "https://www.qatarenergy.qa/en"),
        ("민간항공청 (CAA)", "https://caa.gov.qa/en/"),
        ("정부 커뮤니케이션실 (GCO)", "https://www.gco.gov.qa/en/")],
    "🏛️ 우리 정부(한국)": [("외교부", "https://www.mofa.go.kr/"),
        ("주카타르대사관", "https://overseas.mofa.go.kr/qa-ko/index.do"),
        ("해외안전여행(0404)", "https://www.0404.go.kr/"),
        ("대통령실", "https://www.president.go.kr/"),
        ("Korea.net", "https://www.korea.net/"),
        ("산업통상부", "https://www.motie.go.kr/"),
        ("국토교통부", "https://www.molit.go.kr/"),
        ("해양수산부", "https://www.mof.go.kr/"),
        ("국방부", "https://www.mnd.go.kr/")],
    "🏛️ 주요국 정부(미·이스라엘·이란 등)": [
        ("美 백악관", "https://www.whitehouse.gov/"),
        ("트럼프 Truth Social (@realDonaldTrump)", "https://truthsocial.com/@realDonaldTrump"),
        ("美 국무부", "https://www.state.gov/"),
        ("美 국방부(펜타곤)", "https://www.defense.gov/"),
        ("美 에너지부(EIA)", "https://www.energy.gov/"),
        ("이스라엘 외교부", "https://www.gov.il/en/departments/ministry_of_foreign_affairs/govil-landing-page"),
        ("이스라엘 총리실(PMO)", "https://www.gov.il/en/departments/pmo/govil-landing-page"),
        ("이스라엘 국방부(IDF)", "https://www.idf.il/en/"),
        ("이란 외교부", "https://en.mfa.gov.ir/"),
        ("이란 대통령실", "https://president.ir/en"),
        ("사우디 외교부", "https://www.mofa.gov.sa/en/"),
        ("UAE 외교부", "https://www.mofa.gov.ae/en"),
        ("UN 안전보장이사회", "https://www.un.org/securitycouncil/")],
    "📑 국내 연구기관": [("대외경제정책연구원(KIEP)", "https://www.kiep.go.kr/"),
        ("신흥지역정보 종합지식포털(EMERiCs)", "https://www.emerics.org:446/index.do"),
        ("KDI 경제교육·정보센터(EIEC)", "https://eiec.kdi.re.kr/"),
        ("KDI 한국개발연구원", "https://www.kdi.re.kr/"),
        ("에너지경제연구원(KEEI)", "https://www.keei.re.kr/"),
        ("국제금융센터(KCIF)", "https://www.kcif.or.kr/"),
        ("한국은행(BOK)", "https://www.bok.or.kr/"),
        ("산업연구원(KIET)", "https://www.kiet.re.kr/"),
        ("한국가스공사(KOGAS)", "https://www.kogas.or.kr/"),
        ("한국석유공사 오피넷(유가)", "https://www.opinet.co.kr/"),
        ("KOTRA 해외시장뉴스", "https://dream.kotra.or.kr/"),
        ("KOTRA 도하무역관", "https://www.kotra.or.kr/doha"),
        ("현대경제연구원(HRI)", "http://www.hri.co.kr/"),
        ("삼성글로벌리서치(SGR)", "https://www.samsungsgr.com/"),
        ("LG경영연구원", "https://www.lgbr.co.kr/"),
        ("포스코경영연구원(POSRI)", "https://www.posri.re.kr/"),
        ("하나금융경영연구소", "https://www.hanaif.re.kr/"),
        ("삼정KPMG 경제연구원(ERI)", "https://kpmg.com/kr/ko/insights/eri.html"),
        ("삼일PwC(Insights)", "https://www.pwc.com/kr/ko/insights.html"),
        ("딜로이트 안진(Insights)", "https://www2.deloitte.com/kr/ko/insights.html"),
        ("EY한영", "https://www.ey.com/ko_kr"),
        ("맥킨지 코리아", "https://www.mckinsey.com/kr/our-insights/mckinsey-insights"),
        ("BCG 코리아", "https://www.bcg.com/korea"),
        ("한국무역협회(KITA)", "https://www.kita.net/"),
        ("무역협회 국제무역통상연구원", "https://iit.kita.net/"),
        ("자본시장연구원(KCMI)", "https://www.kcmi.re.kr/"),
        ("국립외교원(IFANS)", "https://www.ifans.go.kr/"),
        ("아산정책연구원", "https://www.asaninst.org/"),
        ("세종연구소", "https://www.sejong.org/")],
    "🌐 해외 연구기관": [("IEA 국제에너지기구", "https://www.iea.org/"),
        ("OPEC", "https://www.opec.org/"),
        ("美 EIA 에너지정보청", "https://www.eia.gov/"),
        ("IMF", "https://www.imf.org/"),
        ("World Bank", "https://www.worldbank.org/"),
        ("IISS", "https://www.iiss.org/"),
        ("Chatham House", "https://www.chathamhouse.org/"),
        ("CSIS", "https://www.csis.org/"),
        ("Brookings", "https://www.brookings.edu/"),
        ("Carnegie", "https://carnegieendowment.org/"),
        ("Atlantic Council", "https://www.atlanticcouncil.org/"),
        ("Council on Foreign Relations (CFR)", "https://www.cfr.org/"),
        ("Int'l Crisis Group", "https://www.crisisgroup.org/"),
        ("Middle East Institute", "https://www.mei.edu/"),
        ("Middle East Council(도하)", "https://mecouncil.org/"),
        ("Al Jazeera Centre for Studies", "https://studies.aljazeera.net/en"),
        ("Eurasia Group", "https://www.eurasiagroup.net/"),
        ("The Economist — ME·Africa", "https://www.economist.com/middle-east-and-africa"),
        ("Economist Intelligence(EIU)", "https://www.eiu.com/"),
        ("Foreign Affairs — ME", "https://www.foreignaffairs.com/middle-east"),
        ("Foreign Policy", "https://foreignpolicy.com/"),
        ("Oxford Economics", "https://www.oxfordeconomics.com/"),
        ("Peterson Institute(PIIE)", "https://www.piie.com/"),
        ("RUSI", "https://www.rusi.org/"),
        ("S&P Global Commodity Insights", "https://www.spglobal.com/commodityinsights/"),
        ("Baker Institute(에너지·카타르 LNG)", "https://www.bakerinstitute.org/"),
        ("Oxford Institute for Energy Studies", "https://www.oxfordenergy.org/"),
        ("GECF 가스수출국포럼", "https://www.gecf.org/"),
        ("IEEFA 에너지경제·재무분석연구소", "https://ieefa.org/"),
        ("Wood Mackenzie", "https://www.woodmac.com/"),
        ("Rystad Energy", "https://www.rystadenergy.com/"),
        ("AGSIW 아랍걸프국연구소", "https://agsiw.org/"),
        ("The Washington Institute", "https://www.washingtoninstitute.org/"),
        ("ECFR 유럽외교협회", "https://ecfr.eu/"),
        ("Control Risks(지정학·공급망 리스크)", "https://www.controlrisks.com/"),
        ("Moody's", "https://www.moodys.com/"),
        ("Fitch Ratings", "https://www.fitchratings.com/"),
        ("McKinsey & Company", "https://www.mckinsey.com/"),
        ("BCG 보스턴컨설팅그룹", "https://www.bcg.com/"),
        ("Bain & Company", "https://www.bain.com/"),
        ("Deloitte", "https://www.deloitte.com/"),
        ("PwC", "https://www.pwc.com/"),
        ("KPMG", "https://kpmg.com/"),
        ("EY", "https://www.ey.com/")],
}

# 바로가기 대분류: 언론 매체 / 정부 / 유관기관·연구소 (각 아래에 세부 그룹 배치)
QUICK_SECTIONS = [
    ("📰 언론 매체", ["🇶🇦 카타르 현지 매체", "🇮🇷 이란·역내 매체", "🌐 해외(미국·유럽 등) 매체",
                   "🇰🇷 국내 종합·방송", "🇰🇷 국내 경제지"]),
    ("🏛️ 정부", ["🏛️ 카타르 정부", "🏛️ 우리 정부(한국)", "🏛️ 주요국 정부(미·이스라엘·이란 등)"]),
    ("📑 유관기관·연구소", ["📑 국내 연구기관", "🌐 해외 연구기관"]),
]

# ───────────── 다국어(i18n): 한국어(기본)·영어·아랍어 ─────────────
LANGS = ["ko", "en", "ar"]
LANG_NAME = {"ko": "한국어", "en": "English", "ar": "العربية"}

QSEC_I18N = {
    "📰 언론 매체": {"en": "📰 Media", "ar": "📰 وسائل الإعلام"},
    "🏛️ 정부": {"en": "🏛️ Government", "ar": "🏛️ الجهات الحكومية"},
    "📑 유관기관·연구소": {"en": "📑 Institutions & Research", "ar": "📑 المؤسسات ومراكز الأبحاث"},
}
QGROUP_I18N = {
    "🇶🇦 카타르 현지 매체": {"en": "🇶🇦 Qatar local media", "ar": "🇶🇦 وسائل إعلام قطرية"},
    "🇮🇷 이란·역내 매체": {"en": "🇮🇷 Iran & regional media", "ar": "🇮🇷 إعلام إيراني وإقليمي"},
    "🌐 해외(미국·유럽 등) 매체": {"en": "🌐 Global media (US·Europe)", "ar": "🌐 إعلام دولي (أمريكا·أوروبا)"},
    "🇰🇷 국내 종합·방송": {"en": "🇰🇷 Korea — general & broadcast", "ar": "🇰🇷 كوريا — عام وبث"},
    "🇰🇷 국내 경제지": {"en": "🇰🇷 Korea — business press", "ar": "🇰🇷 كوريا — صحافة اقتصادية"},
    "🏛️ 카타르 정부": {"en": "🏛️ Qatar government", "ar": "🏛️ حكومة قطر"},
    "🏛️ 우리 정부(한국)": {"en": "🏛️ Korean government", "ar": "🏛️ الحكومة الكورية"},
    "🏛️ 주요국 정부(미·이스라엘·이란 등)": {"en": "🏛️ Key governments (US·Israel·Iran, etc.)", "ar": "🏛️ حكومات رئيسية (الولايات المتحدة·إسرائيل·إيران، إلخ)"},
    "📑 국내 연구기관": {"en": "📑 Korean research institutes", "ar": "📑 معاهد بحثية كورية"},
    "🌐 해외 연구기관": {"en": "🌐 Global research institutes", "ar": "🌐 معاهد بحثية دولية"},
}

LANG = {
 "ko": {
  "dir": "ltr", "html": "ko",
  "title": "카타르·중동 정세 일간·주간 언론 모니터링", "title2": "Qatar & Middle East — Daily·Weekly Media Monitor",
  "title_wk": "카타르·중동 정세 주간 언론 모니터링", "title2_wk": "Qatar & Middle East — Weekly Media Monitor",
  "subtitle": ("매일 두 차례(카타르 시각 07:00, 15:30), 카타르·이란·기타 주요 국가·한국 주요 언론 보도를 취합하여 "
               "이슈별 AI 요약과 원문 링크를 제공합니다. 유관기관 최신 보고서 목록도 하단에서 참고하실 수 있으며, "
               "매주 일요일에는 전 주를 종합한 주간 리포트가 함께 발행됩니다. [주카타르대사관 Commercial Section · 도하무역관]"),
  "updated": "모니터링 일시", "tz": "카타르시간", "coverage": "모니터링 기간", "ed_result_head": "이번 회차 모니터링 결과",
  "two_wk": "(주간)", "two_dl": "(일간)", "wk_range": "지난주 일 07:00 ~ 당일 07:00",
  "win_am": "전일 15:30 ~ 당일 07:00", "win_pm": "당일 07:00 ~ 당일 15:30", "win_pre": "전일 07:00 ~ 전일 15:30",
  "counts": "카타르 <b>{q}</b>건 · 중동 정세 <b>{me}</b>건", "counts_label": "모니터링 건수",
  "scope": ("<b>모니터링 부문</b> — 카타르와 관련된 중동 정세를 전쟁·군사, 외교·중재, 에너지·유가·LNG, "
            "물류·해상안전(호르무즈·홍해), 경제·통상, 항공·교민 등 위주로 정리"),
  "arch_view": "🗂️ 지난 회차 보기:", "arch_latest": "이번 회차 (최신)", "arch_daily": "지난 회차", "arch_weekly": "주간 종합", "arch_all": "전체 회차", "sel_d": "일간", "sel_w": "주간", "sister": "✈️ 항공 모니터링",
  "search_ph": "키워드로 요약·기사·매체 필터 (예: LNG, 호르무즈, 유가)",
  "search_hint": ("※ 이 페이지에 표시된 <b>뉴스 제목·요약문·매체명</b>에서 검색어가 보이는 항목만 남기는 방식입니다"
                  "(기사 원문 전체나 지난 회차는 검색 대상이 아니며, 지난 회차는 위 콤보박스로 열어 검색)."),
  "search_count": "건 표시",
  "sum_head": "🧭 주요 이슈별 요약", "sum_head_today": "🧭 주요 이슈별 요약", "sum_head_flat": "🧭 주요 핵심 요약", "sum_head_wk": "🧭 지난주 언론 동향", "ai": "AI 자동요약",
  "sum_none_body": "요약 일시 미생성 — 다음 갱신에 자동 재시도됩니다. 아래 기사 목록은 정상입니다.", "diag": "진단",
  "issue": "이슈", "key_sum": "핵심 요약", "key_fig": "핵심 수치", "nomap": "관련 링크 매핑 없음",
  "qbox": "카타르 영향·피해", "links_fold": "🔗 이 이슈 관련 보도·링크 펼쳐보기",
  "g_qatar": "🇶🇦 카타르 현지", "g_iran": "🇮🇷 이란·역내", "g_over": "🌐 해외(미국·유럽 등)", "g_korea": "🇰🇷 국내(한국)",
  "flag": "카타르",
  "full_summary": "전체 기사 목록 (총 {n}건)", "full_note": "(카타르·이란·해외·한국)", "expand": "펼쳐보기", "collapse": "접기",
  "col_qatar": "🇶🇦 카타르", "col_iran": "🇮🇷 이란·역내", "col_over": "🌐 해외(미국·유럽 등)", "col_korea": "🇰🇷 국내(한국)",
  "dl_label": "다운로드", "dl_xlsx": "⬇ 엑셀", "dl_docx": "⬇ 워드", "x_s1": "이슈별 요약", "x_s2": "기사 목록", "x_no": "번호", "x_issue": "이슈", "x_sum": "요약", "x_media": "매체", "x_art": "기사 제목", "x_dt": "보도일시", "w_media": "발췌 매체", "mon_fname": "언론모니터링", "w_sumhead": "이슈별 요약",
  "empty_q": "이번 창(window)에 카타르 직접 관련 신규 기사 없음", "empty_over": "이번 창에 해외 신규 기사 없음",
  "empty_iran": "이번 창에 이란·역내 매체 신규 기사 없음", "empty_korea": "이번 창에 국내 신규 기사 없음",
  "rep_head": "중동 정세 심층 분석·보고서", "rep_note": "(국내외 연구기관 등)", "rep_badge": "최신순", "rep_new": "이번 회차 신규",
  "t_qatar": "카타르", "t_iran": "이란", "t_over": "해외", "t_korea": "국내",
  "wk_head": "🗓️ 지난주 언론 동향", "wk_open": "주간 리포트 단독 페이지로 열기 →", "wk_cta": "지난주 종합 동향 보러가기", "wk_cta_sub": "카타르 정부동향·언론동향 주간 종합", "wk_none": "주간 요약 미생성 — 다음 갱신에 재시도됩니다.",
  "quick_head": "언론매체·정부·기관 링크모음", "quick_note": "(가나다·알파벳순)",
  "tl_head": "중동 전쟁 타임라인 (2026)", "tl_note": "2026. 2. 28. 발발 이후 주요 사건 · 최신순 · 공신력 있는 공개 보도를 교차 확인해 정리, 새 사건마다 갱신", "tl_q": "카타르",
  "bg_tag": "배경", "bg_head": "중동 전쟁 배경 및 추이", "bg_link": "배경·추이", "tl_pre": "2026 중동 전쟁 ", "tl_link": "타임라인",
  "tl_tag": "참고", "tl_back": "← 모니터로 돌아가기", "tl_src_label": "출처", "tl_src_note": "2026. 2. 28. 발발 이후 주요 사건을 최신순으로 정리하며, 새 사건이 생길 때마다 갱신합니다. 위 공신력 있는 공개 출처를 교차 확인해 작성했으며, 세부 수치·표현은 각 매체·1차 발표 확인을 권장합니다.",
  "tl_all": "전체", "tl_qonly": "카타르만", "tl_qex": "카타르 제외", "tl_dl": "⬇ 엑셀 다운로드", "tl_c_date": "날짜", "tl_c_cat": "구분", "tl_c_event": "사건", "tl_c_detail": "상세", "tl_c_link": "관련 기사", "tl_link_go": "바로가기", "tl_cat_gen": "일반", "tl_fname": "중동전쟁_타임라인", "tl_sheet": "타임라인",
  "gov_head": "🏛️ 정세 관련 카타르 정부 동향", "gov_head_wk": "🏛️ 지난주 카타르 정부 동향", "gov_none": "이번 모니터링 기간 중 특이사항 없음",
  "foot": ("본 페이지는 카타르·이란·기타 주요 국가 및 한국의 공개 언론 보도와 유관기관 자료를 자동으로 수집·요약합니다. "
           "뉴스는 Google 뉴스 RSS 피드와 네이버 뉴스 검색, 알자지라·BBC 등 매체 RSS를 카타르·중동·에너지 등 키워드로 조회해 모으고, "
           "심층 보고서는 국내외 연구기관·국제기구·컨설팅펌의 발간물 게시판·RSS를 직접 수집(발행처 도메인 대상 뉴스 검색으로 보강)하며, "
           "중동 정세·이란 전쟁과 그 산업·공급망·에너지 여파에 관한 분석·보고서만 선별합니다. 보고서 목록은 개전(2026-02-28) 이후 발행분을 국내·해외로 나눠 발행일 최신순으로 누적합니다. "
           "수집·요약은 각 매체가 공개한 제목과 요약 발췌(스니펫)를 근거로 하며, 유료 구독·멤버십 매체의 기사 전문은 제공된 원문 링크를 통해 독자께서 해당 매체에 직접 로그인·구독하셔야 열람하실 수 있습니다. "
           "수집된 기사는 Anthropic Claude(Sonnet 5) AI가 이슈별로 자동 분류·요약하고 영어·아랍어로 번역하며, "
           "전 과정은 GitHub Actions로 하루 두 번(카타르 시각 07:00·15:30) 자동 실행·게시됩니다. "
           "또한 정세 관련 카타르 정부 동향 섹션은 카타르 국왕(Emir)·총리·외교부·국방부·내무부·정부커뮤니케이션실(GCO)·카타르에너지·국영통신(QNA) 등 카타르 정부·국영기관의 전쟁·정세 관련 공식 성명·발표·조치만 별도로 선별해 정리한 항목입니다. "
           "자동 수집 특성상 일부 기사·보고서들이 누락될 수 있사오니, 중요한 이슈는 각 원문과 추가 검색을 통해 재확인하시기 바랍니다."),
  "sign": "- 주카타르대사관 Commercial Section · 도하무역관", "org": "주카타르대사관 Commercial Section · 도하무역관",
  "ago_min": "{n}분 전", "ago_hr": "{n}시간 전", "ago_day": "{n}일 전",
  "daily_no": "일간 제{n}호", "weekly_no": "주간 제{n}호", "daily_demo": "일간(시범)", "ed_daily": "일간", "ed_weekly": "주간",
  "no_only": "제{n}호", "wk_incl": " (주간)", "wdays": ["월","화","수","목","금","토","일"],
 },
 "en": {
  "dir": "ltr", "html": "en",
  "title": "Qatar & Middle East — Daily·Weekly Media Monitor", "title2": "", "title_wk": "Qatar & Middle East — Weekly Media Monitor", "title2_wk": "",
  "subtitle": ("Twice a day (07:00 and 15:30 Qatar time), major coverage from Qatari, Iranian, other major countries' and Korean outlets "
               "is compiled into AI issue summaries with source links. A list of the latest reports from relevant institutions is also "
               "available for reference lower on the page, and every Sunday a weekly report recapping the past week is published. "
               "[Commercial Section, Embassy of the Republic of Korea in Qatar · KOTRA Doha]"),
  "updated": "Monitored at", "tz": "Qatar time", "coverage": "Monitoring period", "ed_result_head": "This Edition's Monitoring Results",
  "two_wk": "(Weekly)", "two_dl": "(Daily)", "wk_range": "Last Sunday 07:00 ~ today 07:00",
  "win_am": "Prev day 15:30 – same day 07:00", "win_pm": "Same day 07:00 – 15:30", "win_pre": "Prev day 07:00 – 15:30",
  "counts": "Qatar <b>{q}</b> · Middle East <b>{me}</b>", "counts_label": "Monitored items",
  "scope": ("<b>Coverage focus</b> — Qatar-related Middle East developments in war &amp; military, "
            "diplomacy &amp; mediation, energy·oil·LNG, logistics &amp; maritime security (Hormuz/Red Sea), "
            "economy &amp; trade, aviation·citizens, etc."),
  "arch_view": "🗂️ Past editions:", "arch_latest": "Current edition (latest)", "arch_daily": "Daily", "arch_weekly": "Weekly", "arch_all": "All editions", "sel_d": "Daily", "sel_w": "Weekly", "sister": "✈️ Flight monitor",
  "search_ph": "Filter summaries · articles · outlets (e.g. LNG, Hormuz, oil)",
  "search_hint": ("※ Filters items on this page whose <b>headline, summary or outlet name</b> contains your keyword "
                  "(full article text and past editions are not searched; open a past edition from the selector above to search it)."),
  "search_count": " shown",
  "sum_head": "🧭 Key issue briefs", "sum_head_today": "🧭 Key issue briefs", "sum_head_flat": "🧭 Key summary", "sum_head_wk": "🧭 Last week — media trends", "ai": "AI summary",
  "sum_none_body": "Summary not generated this time — it will retry on the next update. The article lists below are fine.", "diag": "Diagnostics",
  "issue": "Issue", "key_sum": "Key summary", "key_fig": "Key figures", "nomap": "No linked articles mapped",
  "qbox": "Impact on Qatar", "links_fold": "🔗 Show related articles for this issue",
  "g_qatar": "🇶🇦 Qatar (local)", "g_iran": "🇮🇷 Iran & regional", "g_over": "🌐 Global (US·Europe)", "g_korea": "🇰🇷 Korea",
  "flag": "Qatar",
  "full_summary": "Full article list (total {n})", "full_note": "(Qatar·Iran·Global·Korea)", "expand": "Expand", "collapse": "Collapse",
  "col_qatar": "🇶🇦 Qatar", "col_iran": "🇮🇷 Iran & regional", "col_over": "🌐 Global (US·Europe)", "col_korea": "🇰🇷 Korea",
  "dl_label": "Download", "dl_xlsx": "⬇ Excel", "dl_docx": "⬇ Word", "x_s1": "Issue summaries", "x_s2": "Article list", "x_no": "No.", "x_issue": "Issue", "x_sum": "Summary", "x_media": "Outlet", "x_art": "Article", "x_dt": "Published", "w_media": "Cited outlets", "mon_fname": "media_monitor", "w_sumhead": "Issue summaries",
  "empty_q": "No new Qatar-related articles in this window", "empty_over": "No new global articles in this window",
  "empty_iran": "No new Iran/regional articles in this window", "empty_korea": "No new Korean articles in this window",
  "rep_head": "Middle East — in-depth analysis & reports", "rep_note": "(Research institutes, etc.)", "rep_badge": "Newest", "rep_new": "New this edition",
  "t_qatar": "Qatar", "t_iran": "Iran", "t_over": "Global", "t_korea": "Korea",
  "wk_head": "🗓️ Last week — media trends", "wk_open": "Open the weekly report as a standalone page →", "wk_cta": "View last week's digest", "wk_cta_sub": "Weekly digest — Qatar govt & media trends", "wk_none": "Weekly summary not generated — will retry next update.",
  "quick_head": "Media · Government · Institutions — links", "quick_note": "(sorted alphabetically)",
  "tl_head": "Middle East War Timeline (2026)", "tl_note": "Key events since the Feb 28, 2026 outbreak · newest first · cross-checked against credible public reporting, updated as events occur", "tl_q": "Qatar",
  "bg_tag": "Background", "bg_head": "War Background \u0026 Trajectory (Korean)", "bg_link": "Background", "tl_pre": "War ", "tl_link": "Timeline (2026)",
  "tl_tag": "Ref", "tl_back": "← Back to the monitor", "tl_src_label": "Sources", "tl_src_note": "Key events since the Feb 28, 2026 outbreak, newest first, updated as new events occur. Compiled by cross-checking the credible public sources above; please verify specific figures and wording against each outlet and primary announcements.",
  "tl_all": "All", "tl_qonly": "Qatar only", "tl_qex": "Exclude Qatar", "tl_dl": "⬇ Download Excel", "tl_c_date": "Date", "tl_c_cat": "Category", "tl_c_event": "Event", "tl_c_detail": "Details", "tl_c_link": "Article", "tl_link_go": "Open", "tl_cat_gen": "General", "tl_fname": "MiddleEast_War_Timeline", "tl_sheet": "Timeline",
  "gov_head": "🏛️ Qatar government activity", "gov_head_wk": "🏛️ Last week — Qatar government activity", "gov_none": "No notable developments during this monitoring window.",
  "foot": ("This page automatically collects and summarizes public news coverage and material from relevant institutions "
           "across Qatar, Iran, other major countries and Korea. News is gathered by querying Google News RSS feeds, Naver News search, "
           "and outlet RSS (Al Jazeera, BBC, etc.) with keywords such as Qatar, the Middle East and energy; in-depth reports "
           "are collected directly from the publication boards and RSS of domestic and international research institutes, international organizations and consultancies "
           "(supplemented by news search targeting those publishers), keeping only analyses and reports on the Middle East situation, the Iran war and their industrial, supply-chain and energy repercussions. "
           "The report list accumulates items published since the war's outbreak (2026-02-28), split into domestic and overseas and ordered by publication date (newest first). "
           "Collection and summarization rely on each outlet's publicly available headline and snippet; "
           "for subscription or paywalled outlets, the full article can be opened through the provided source link only after the reader signs in or subscribes to that outlet directly. "
           "The collected articles are automatically clustered and summarized by issue, "
           "and translated into English and Arabic, by Anthropic Claude (Sonnet 5) AI. The whole process runs and publishes automatically "
           "twice a day (07:00 and 15:30 Qatar time) via GitHub Actions. The Qatar government activity section separately curates only official statements, announcements and actions on the war and regional situation by Qatar government and state entities — the Emir, the Prime Minister, the ministries of Foreign Affairs, Defense and Interior, the Government Communications Office (GCO), QatarEnergy and the state news agency (QNA). Owing to automated collection some articles or reports may be missed, "
           "so please re-verify important issues against the original sources and further searches."),
  "sign": "- Embassy of the Republic of Korea in Qatar, Commercial Section · KOTRA Doha", "org": "Embassy of the Republic of Korea in Qatar, Commercial Section · KOTRA Doha",
  "ago_min": "{n}m ago", "ago_hr": "{n}h ago", "ago_day": "{n}d ago",
  "daily_no": "Daily No.{n}", "weekly_no": "Weekly No.{n}", "daily_demo": "Daily (preview)", "ed_daily": "Daily", "ed_weekly": "Weekly",
  "no_only": "No.{n}", "wk_incl": " (+wk)", "wdays": ["Mon","Tue","Wed","Thu","Fri","Sat","Sun"],
 },
 "ar": {
  "dir": "rtl", "html": "ar",
  "title": "رصد الإعلام اليومي والأسبوعي: قطر والشرق الأوسط", "title2": "", "title_wk": "رصد الإعلام الأسبوعي: قطر والشرق الأوسط", "title2_wk": "",
  "subtitle": ("مرّتين يوميًا (07:00 و15:30 بتوقيت قطر) تُجمَّع أبرز تقارير الإعلام القطري والإيراني وسائر الدول الرئيسية والكوري في "
               "ملخصات بالذكاء الاصطناعي حسب القضية مع روابط المصادر. كما تتوفر قائمة بأحدث تقارير المؤسسات المعنية للاطلاع في أسفل الصفحة، "
               "ويصدر كل أحد تقرير أسبوعي يلخّص الأسبوع المنصرم. [القسم التجاري، سفارة جمهورية كوريا لدى قطر · كوترا الدوحة]"),
  "updated": "وقت الرصد", "tz": "بتوقيت قطر", "coverage": "فترة الرصد", "ed_result_head": "نتائج رصد هذا العدد",
  "two_wk": "(أسبوعي)", "two_dl": "(يومي)", "wk_range": "الأحد الماضي 07:00 ~ اليوم 07:00",
  "win_am": "الأمس 15:30 – اليوم 07:00", "win_pm": "اليوم 07:00 – 15:30", "win_pre": "الأمس 07:00 – 15:30",
  "counts": "قطر <b>{q}</b> · الشرق الأوسط <b>{me}</b>", "counts_label": "عدد المرصود",
  "scope": ("<b>مجالات الرصد</b> — تطورات الشرق الأوسط المتعلقة بقطر في الحرب والعسكر، "
            "الدبلوماسية والوساطة، الطاقة والنفط وLNG، اللوجستيات والأمن البحري (هرمز/البحر الأحمر)، "
            "الاقتصاد والتجارة، والطيران والمواطنين، إلخ."),
  "arch_view": "🗂️ الإصدارات السابقة:", "arch_latest": "الإصدار الحالي (الأحدث)", "arch_daily": "يومي", "arch_weekly": "أسبوعي", "arch_all": "كل الإصدارات", "sel_d": "يومي", "sel_w": "أسبوعي", "sister": "✈️ رصد الطيران",
  "search_ph": "تصفية الملخصات · الأخبار · المصادر (مثال: LNG، هرمز، النفط)",
  "search_hint": ("※ تُظهر فقط العناصر التي تحتوي كلمتك في <b>العنوان أو الملخص أو اسم المصدر</b> على هذه الصفحة "
                  "(لا يشمل البحث النص الكامل للمقالات ولا الإصدارات السابقة؛ افتح إصدارًا سابقًا من القائمة أعلاه للبحث فيه)."),
  "search_count": " ظاهر",
  "sum_head": "🧭 أبرز ملخصات القضايا", "sum_head_today": "🧭 أبرز ملخصات القضايا", "sum_head_flat": "🧭 الملخص الرئيسي", "sum_head_wk": "🧭 الأسبوع الماضي — اتجاهات الإعلام", "ai": "ملخص آلي",
  "sum_none_body": "لم يُنشأ الملخص هذه المرة — ستُعاد المحاولة في التحديث التالي. قوائم الأخبار أدناه سليمة.", "diag": "تشخيص",
  "issue": "قضية", "key_sum": "الملخص الرئيسي", "key_fig": "أرقام رئيسية", "nomap": "لا مقالات مرتبطة",
  "qbox": "الأثر على قطر", "links_fold": "🔗 عرض الأخبار والروابط المتعلقة بهذه القضية",
  "g_qatar": "🇶🇦 قطر (محلي)", "g_iran": "🇮🇷 إيران والإقليم", "g_over": "🌐 دولي (أمريكا·أوروبا)", "g_korea": "🇰🇷 كوريا",
  "flag": "قطر",
  "full_summary": "قائمة الأخبار الكاملة (الإجمالي {n})", "full_note": "(قطر·إيران·دولي·كوريا)", "expand": "توسيع", "collapse": "طيّ",
  "col_qatar": "🇶🇦 قطر", "col_iran": "🇮🇷 إيران والإقليم", "col_over": "🌐 دولي (أمريكا·أوروبا)", "col_korea": "🇰🇷 كوريا",
  "dl_label": "تنزيل", "dl_xlsx": "⬇ Excel", "dl_docx": "⬇ Word", "x_s1": "ملخصات القضايا", "x_s2": "قائمة المقالات", "x_no": "الرقم", "x_issue": "القضية", "x_sum": "الملخص", "x_media": "الوسيلة", "x_art": "المقال", "x_dt": "تاريخ النشر", "w_media": "الوسائل", "mon_fname": "rasd_iaalam", "w_sumhead": "ملخصات القضايا",
  "empty_q": "لا مقالات جديدة متعلقة بقطر في هذه الفترة", "empty_over": "لا مقالات دولية جديدة في هذه الفترة",
  "empty_iran": "لا مقالات إيرانية/إقليمية جديدة في هذه الفترة", "empty_korea": "لا مقالات كورية جديدة في هذه الفترة",
  "rep_head": "الشرق الأوسط — تحليلات وتقارير معمّقة", "rep_note": "(مراكز الأبحاث وغيرها)", "rep_badge": "الأحدث", "rep_new": "جديد بهذا الإصدار",
  "t_qatar": "قطر", "t_iran": "إيران", "t_over": "دولي", "t_korea": "كوريا",
  "wk_head": "🗓️ الأسبوع الماضي — اتجاهات الإعلام", "wk_open": "افتح التقرير الأسبوعي كصفحة مستقلة →", "wk_cta": "عرض موجز الأسبوع الماضي", "wk_cta_sub": "الموجز الأسبوعي — نشاط الحكومة القطرية واتجاهات الإعلام", "wk_none": "لم يُنشأ الموجز الأسبوعي — ستُعاد المحاولة في التحديث التالي.",
  "quick_head": "روابط الإعلام والحكومة والمؤسسات", "quick_note": "(مرتّبة أبجديًا)",
  "tl_head": "الجدول الزمني لحرب الشرق الأوسط (2026)", "tl_note": "أبرز الأحداث منذ اندلاع الحرب في 28 فبراير 2026 · الأحدث أولاً · جُمِعت بالتحقّق المتقاطع من تقارير عامة موثوقة، وتُحدَّث مع كل حدث جديد", "tl_q": "قطر",
  "bg_tag": "خلفية", "bg_head": "خلفية الحرب ومسارها (بالكورية)", "bg_link": "الخلفية", "tl_link": "الجدول الزمني (2026)",
  "tl_tag": "مرجع", "tl_back": "← العودة إلى الراصد", "tl_src_label": "المصادر", "tl_src_note": "أبرز الأحداث منذ اندلاع الحرب في 28 فبراير 2026، الأحدث أولاً، وتُحدَّث مع كل حدث جديد. جُمِعت بالتحقّق المتقاطع من المصادر العامة الموثوقة أعلاه؛ ويُرجى التحقّق من الأرقام والصياغة الدقيقة لدى كل مصدر والإعلانات الأولية.",
  "tl_all": "الكل", "tl_qonly": "قطر فقط", "tl_qex": "استثناء قطر", "tl_dl": "⬇ تنزيل Excel", "tl_c_date": "التاريخ", "tl_c_cat": "الفئة", "tl_c_event": "الحدث", "tl_c_detail": "التفاصيل", "tl_c_link": "المقال", "tl_link_go": "فتح", "tl_cat_gen": "عام", "tl_fname": "timeline_alsharq_alawsat", "tl_sheet": "الجدول الزمني",
  "gov_head": "🏛️ نشاط الحكومة القطرية", "gov_head_wk": "🏛️ الأسبوع الماضي — نشاط الحكومة القطرية", "gov_none": "لا توجد مستجدات تُذكر خلال فترة الرصد هذه.",
  "foot": ("تجمّع هذه الصفحة وتلخّص تلقائيًا التغطيات الإعلامية العامة ومواد الجهات المعنية في قطر وإيران وسائر الدول الرئيسية وكوريا. "
           "تُجمَع الأخبار عبر استعلام خلاصات Google News RSS وبحث أخبار Naver وخلاصات RSS لوسائل الإعلام (الجزيرة وBBC وغيرها) "
           "بكلمات مفتاحية مثل قطر والشرق الأوسط والطاقة؛ وتُجمَع التقارير المعمّقة مباشرةً من لوحات إصدارات وخلاصات RSS لمراكز الأبحاث المحلية والدولية والمنظمات الدولية وشركات الاستشارات "
           "(مع تعزيزها ببحث إخباري يستهدف تلك الجهات)، مع الإبقاء فقط على التحليلات والتقارير المتعلقة بأوضاع الشرق الأوسط وحرب إيران وتداعياتها الصناعية وسلاسل التوريد والطاقة. "
           "وتتراكم قائمة التقارير منذ اندلاع الحرب (2026-02-28)، مقسّمةً إلى محلية ودولية ومرتّبةً بحسب تاريخ النشر (الأحدث أولًا). "
           "ويعتمد الجمع والتلخيص على العنوان والمقتطف المتاحَين علنًا لكل وسيلة؛ "
           "أمّا النص الكامل لوسائل الاشتراك المدفوع فلا يُتاح الاطلاع عليه إلا عبر رابط المصدر المرفق وبعد أن يسجّل القارئ دخوله أو يشترك في تلك الوسيلة مباشرةً. "
           "وتُصنَّف المقالات المجمّعة وتُلخَّص تلقائيًا حسب القضية وتُترجَم إلى الإنجليزية والعربية "
           "بواسطة Anthropic Claude (Sonnet 5) للذكاء الاصطناعي. وتُنفَّذ العملية بأكملها وتُنشَر تلقائيًا مرّتين يوميًا (07:00 و15:30 بتوقيت قطر) عبر GitHub Actions. "
           "ويُفرد قسم نشاط الحكومة القطرية البيانات والإعلانات والإجراءات الرسمية المتعلقة بالحرب والأوضاع الإقليمية الصادرة عن حكومة قطر وجهاتها الرسمية فقط — الأمير ورئيس مجلس الوزراء ووزارات الخارجية والدفاع والداخلية ومكتب الاتصال الحكومي (GCO) وقطر للطاقة ووكالة الأنباء القطرية (قنا). "
           "ونظرًا لطبيعة الجمع التلقائي قد تُغفل بعض المقالات أو التقارير، لذا يُرجى التحقق من القضايا المهمة عبر المصادر الأصلية وعمليات بحث إضافية."),
  "sign": "- سفارة جمهورية كوريا لدى قطر، القسم التجاري · كوترا الدوحة", "org": "سفارة جمهورية كوريا لدى قطر، القسم التجاري · كوترا الدوحة",
  "ago_min": "منذ {n} د", "ago_hr": "منذ {n} س", "ago_day": "منذ {n} ي",
  "daily_no": "يومي رقم {n}", "weekly_no": "أسبوعي رقم {n}", "daily_demo": "يومي (تجريبي)", "ed_daily": "يومي", "ed_weekly": "أسبوعي",
  "no_only": "رقم {n}", "wk_incl": " (أسبوعي)", "wdays": ["الإثنين","الثلاثاء","الأربعاء","الخميس","الجمعة","السبت","الأحد"],
 },
}

MAX_PER_SECTION = 60
POOL_FOR_ISSUES = 72          # 사안 분류에 넘길 기사 수(Sonnet 5 대용량 컨텍스트 — 원산지 고루 반영·중요 기사 누락 방지)
DESC_MAX = 220                # 각 기사 desc를 프롬프트에 넣을 때 최대 길이
ARCHIVE_MANIFEST_DAYS = 60    # 드롭다운(매니페스트)에 노출할 최근 회차 기간(일). 그 이전은 '전체 회차' 페이지로만(파일은 전부 보존·삭제 없음)
SITE_BASE = "/qatar-media-monitor/"
try:                       # 중동 전쟁 배경 페이지(background-ko.html) 생성 모듈
    import background as _bg
except Exception as _e:    # 모듈이 없어도 나머지 파이프라인은 정상 동작
    _bg = None
    print(f"[warn] background module unavailable: {_e}")

# 배경 페이지 en/ar 자동 번역기(라인 단위·국문 해시 캐시) — 한 번 생성해 재사용. LLM은 gemini_generate 주입.
_BG_TRANSLATOR = None
def _bg_translator():
    global _BG_TRANSLATOR
    if _BG_TRANSLATOR is None:
        try:
            import background_i18n as _bgi
            _BG_TRANSLATOR = _bgi.make_translator(gemini_generate)
        except Exception as ex:
            print(f"[warn] background i18n translator unavailable: {ex}")
            _BG_TRANSLATOR = False
    return _BG_TRANSLATOR or None

FLIGHT_URL = "https://kotradoha.github.io/qatar-korea-flight-monitor/"   # 자매 사이트(항공 모니터링)
ISSUE_BASE = (2026, 8, 1)     # 제1호 기준일(오전 7시 회차 = 일간 제1호)
WEEKLY_WEEKDAY = 6            # 주간 종합 리포트 생성 요일(월=0…일=6 → 일요일 오전 회차)
WEEKLY_LOOKBACK_DAYS = 7      # 주간 리포트 커버 기간(일)
REPORT_PERSIST_DAYS = 180     # (참고용) 롤링 유지 기간 — 실제 하한은 아래 REPORT_FLOOR_DATE 우선
# 중동전쟁 개전일(2026-02-28) 이후 발간 보고서는 계속 누적 보관 — 이 날짜를 하한으로 고정.
REPORT_FLOOR_DATE = datetime(2026, 2, 28, tzinfo=timezone.utc)
REPORT_QUERY_DAYS = 120       # 보고서 수집 쿼리 조회 기간(Google News when:Nd)
# 심층 리포트는 매 회차 갈아치우지 않고 '쭈욱 누적'(persist_days 이내). 섹션은 누적분 전체를 노출(폴드 기본 접힘).
# 당 회차 새로 유입된 것만 '이번 회차 신규' 표시.
# reports.json 총 보관 개수 상한은 두지 않음(사용자 요청) — 하한 REPORT_FLOOR_DATE(2/28) 이후 발행분은 전부 누적.
REPORT_PER_SOURCE_MAX = 60    # 발행처 편중 완화(단일 피드 폭주만 방지) — 사실상 상한 없이 개전 이후 전부 누적
BOUNDARY_AM = (7, 0)
BOUNDARY_PM = (15, 30)
TZ = timezone(timedelta(hours=3))          # Asia/Qatar (UTC+3)
# 요약 엔진 우선순위(키 접두어로 자동 판별, 되는 것 사용):
#   Claude API(sk-ant-) → OpenRouter(sk-or-) → Groq(gsk_) → Gemini(AQ/AIza) → GitHub Models(ghs_/PAT)
# Claude API(Anthropic·소액·카타르 지원·최고 품질). Haiku 저렴.
ANTHROPIC_MODELS = ["claude-sonnet-5", "claude-haiku-4-5"]
# OpenRouter(무료 모델·GitHub 로그인 가입·OpenAI 호환).
OR_ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"
OR_MODELS = ["openai/gpt-oss-20b:free", "google/gemma-4-31b-it:free",
             "meta-llama/llama-3.3-70b-instruct:free", "openrouter/free"]
# GitHub Models(현재 서비스 종료 진행 중 — 최후 폴백). OpenAI 호환.
GH_ENDPOINT = "https://models.github.ai/inference/chat/completions"
GH_MODELS = ["openai/gpt-4o-mini", "meta/Llama-3.3-70B-Instruct"]
GEMINI_MODELS = ["gemini-2.0-flash-lite", "gemini-2.0-flash"]
GROQ_MODELS = ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"]
# ──────────────────────────────────────────────────────────

feedparser.USER_AGENT = "Mozilla/5.0 (compatible; MideastMediaMonitor/1.0)"
TAG_RE = re.compile(r"<[^>]+>")
HANGUL_RE = re.compile(r"[가-힣]")


def gnews_url(query, lang, when_days=2):
    q = query.replace(" ", "%20")
    w = f"%20when:{int(when_days)}d"
    if lang == "ko":
        return f"https://news.google.com/rss/search?q={q}{w}&hl=ko&gl=KR&ceid=KR:ko"
    if lang == "ar":   # 아랍어(카타르 현지·중동) 네이티브 원문
        return f"https://news.google.com/rss/search?q={q}{w}&hl=ar&gl=QA&ceid=QA:ar"
    if lang == "fa":   # 페르시아어(이란 당사국) 네이티브 원문
        return f"https://news.google.com/rss/search?q={q}{w}&hl=fa&gl=IR&ceid=IR:fa"
    return f"https://news.google.com/rss/search?q={q}{w}&hl=en-US&gl=US&ceid=US:en"


def window_bounds(now_q):
    # 이번 회차가 대표하는 '정기 모니터링 기간'(직전 경계 ~ 이번 경계). 실제 실행 시각이 아니라 07:00/15:30 경계로 고정.
    am = now_q.replace(hour=BOUNDARY_AM[0], minute=BOUNDARY_AM[1], second=0, microsecond=0)
    pm = now_q.replace(hour=BOUNDARY_PM[0], minute=BOUNDARY_PM[1], second=0, microsecond=0)
    if now_q >= pm:
        start, end, slot = am, pm, "pm"                                 # 오늘 07:00 ~ 오늘 15:30
    elif now_q >= am:
        start, end, slot = pm - timedelta(days=1), am, "am"             # 어제 15:30 ~ 오늘 07:00
    else:
        start, end, slot = am - timedelta(days=1), pm - timedelta(days=1), "pre"  # 어제 07:00 ~ 어제 15:30
    return start, end, slot


def entry_time(e):
    for key in ("published_parsed", "updated_parsed"):
        t = e.get(key)
        if t:
            return datetime.fromtimestamp(calendar.timegm(t), tz=timezone.utc)
    return None


def source_of(e, fallback):
    src = e.get("source")
    if isinstance(src, dict) and src.get("title"):
        return src["title"]
    if e.get("source") and getattr(e.get("source"), "title", None):
        return e.source.title
    title = e.get("title", "")
    if " - " in title:
        return title.rsplit(" - ", 1)[1].strip()
    return fallback


def clean_title(t):
    if " - " in t:
        head = t.rsplit(" - ", 1)[0]
        if len(head) > 15:
            return head
    return t


def clean_desc(s):
    s = TAG_RE.sub(" ", s or "")
    s = html.unescape(s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:280]


def has(text, kws):
    low = text.lower()
    return any(k in low for k in kws)


def blocked_source(src):
    low = (src or "").lower()
    return any(b in low for b in BLOCK_SOURCES)


def _build_report_matchers():
    """짧은 영숫자 힌트(hri, kdi, eia…)는 단어경계로 매칭해 'christian⊃hri' 같은 오탐 방지.
    한글·공백·기호 포함 힌트는 부분문자열 매칭."""
    subs, regexes = [], []
    for h in REPORT_HINTS:
        hl = h.lower()
        if re.fullmatch(r"[a-z0-9]+", hl):
            regexes.append(re.compile(r"(?<![a-z0-9])" + re.escape(hl) + r"(?![a-z0-9])"))
        else:
            subs.append(hl)
    return subs, regexes

_REPORT_SUBS, _REPORT_REGEXES = _build_report_matchers()

# 발행처 도메인으로도 보고서 판별(구글뉴스 <source url>=원발행처 도메인). 특히 한국 기관 포착에 유효.
REPORT_DOMAINS = [
    # 한국 국책·공공·민간 연구기관
    "kiep.go.kr", "emerics.org", "kdi.re.kr", "keei.re.kr", "kcif.or.kr", "kiet.re.kr", "ifans.go.kr",
    "asaninst.org", "sejong.org", "kita.net", "kogas.or.kr", "knoc.or.kr",
    "koreaexim.go.kr", "ksure.or.kr", "kotra.or.kr", "hri.co.kr", "samsungsgr.com", "seri.org",
    "lgbr.co.kr", "posri.re.kr", "hanaif.re.kr", "kcmi.re.kr",
    # 해외 연구기관·국제기구·에너지
    "imf.org", "worldbank.org", "oecd.org", "iea.org", "opec.org", "eia.gov", "iiss.org",
    "chathamhouse.org", "csis.org", "brookings.edu", "carnegieendowment.org", "atlanticcouncil.org",
    "crisisgroup.org", "mei.edu", "cfr.org", "eurasiagroup.net", "rystadenergy.com", "woodmac.com",
    "spglobal.com", "economist.com", "eiu.com", "foreignaffairs.com", "foreignpolicy.com",
    "oxfordeconomics.com", "piie.com", "rusi.org", "mecouncil.org", "studies.aljazeera.net",
    "dohainstitute.org", "wilsoncenter.org", "bruegel.org",
    # 글로벌 회계·컨설팅펌
    "kpmg.com", "pwc.com", "deloitte.com", "ey.com", "bcg.com", "bain.com", "mckinsey.com",
    "accenture.com", "oliverwyman.com", "rolandberger.com",
    "kearney.com", "strategyand.pwc.com", "fticonsulting.com", "controlrisks.com", "maplecroft.com",
    # 에너지 전문 연구·인텔리전스
    "bakerinstitute.org", "oxfordenergy.org", "ieefa.org", "energypolicy.columbia.edu",
    "gecf.org", "irena.org", "argusmedia.com", "icis.com", "energyaspects.com",
    # 걸프·중동 싱크탱크
    "agsiw.org", "washingtoninstitute.org", "ecfr.eu", "epc.ae", "grc.net", "lowyinstitute.org",
    "swp-berlin.org", "ifri.org", "clingendael.org", "gmfus.org", "hudson.org", "fdd.org",
    "abhafoundation.org",   # 카타르 알아티야 재단(에너지·지속가능성 싱크탱크)
    # 신용평가·거시
    "moodys.com", "fitchratings.com", "fitchsolutions.com",
    # 국제기구·기타
    "wto.org", "unctad.org", "adb.org", "oxfordbusinessgroup.com",
    # 한국(추가)
    "bok.or.kr",
    # ── 필수 보강: 한국 안보·해운·금융·경제 ──
    "kmi.re.kr", "kida.re.kr", "inss.re.kr", "kif.re.kr", "keri.org",
    # ── 필수 보강: 글로벌 안보·이란·걸프·해운/에너지흐름 ──
    "understandingwar.org", "quincyinst.org", "responsiblestatecraft.org",
    "cnas.org", "belfercenter.org", "gulfif.org", "trendsresearch.org",
    "rasanah-iiis.org", "thesoufancenter.org", "iif.com",
    "kpler.com", "vortexa.com", "energyintel.com", "bourseandbazaar.org", "amwaj.media",
    # 기존 힌트에 도메인 누락분 보강
    "rand.org", "stratfor.com", "merics.org", "ispionline.it",
    "capitaleconomics.com", "geopoliticalfutures.com",
]

def _domain_is_report(shref):
    s = (shref or "").lower()
    return any(dom in s for dom in REPORT_DOMAINS)

# 한국 기관 '자체 발간물' 직접 포착용 — 각 기관 도메인을 구글뉴스 site: 로 조준 수집.
# (기관 자체 RSS는 robots/비표준으로 확인이 어려워, 발행처 도메인을 직접 겨냥하는 방식으로 연결)
# ※ INSTITUTION_BOARDS로 '각 사이트 직접수집'하는 기관은 여기서 제외 — 구글뉴스 site:는 그 기관들의
#   뉴스게시판·입찰공고까지 끌어와 노이즈가 되므로, 직접수집이 안 되는 기관만 구글뉴스로 보강한다.
KO_REPORT_SITE_DOMAINS = [
    "emerics.org", "asaninst.org", "kotra.or.kr", "samsungsgr.com", "posri.re.kr",
    # 컨설팅·경영硏 중 JS 전용이라 직접 파싱이 안 되는 곳은 구글뉴스 site:로 보강(리포트만 필터 통과)
    "lgbr.co.kr", "kpmg.com", "pwc.com", "ey.com",
    # 가스공사·석유공사: 수급계획·시장분석 등 발간물 포착(사내 행정·행사·입찰 뉴스는 제목필터로 제외). 오피넷=순수 시세라 제외
    "kogas.or.kr", "knoc.or.kr",
    # 필수 보강(안보·해운·금융·경제) — site: 직접 조준
    "kmi.re.kr", "kida.re.kr", "inss.re.kr", "kif.re.kr", "keri.org",
]

# 해외 심층보고서 기관 '자체 발간물' 직접 포착용 — INSTITUTION_BOARDS(직접 RSS)에 없는 곳을 구글뉴스 site:로 조준.
#   (이미 reports.json에 풍부히 들어오는 기존 대형 싱크탱크는 키워드 쿼리로 충분 → 여기엔 '신규 핵심 기관'만 넣어
#    누락 없이 확보. 바 site: 결과는 하단 주제·보고서 필터가 중동·에너지만 통과.)
EN_REPORT_SITE_DOMAINS = [
    "understandingwar.org", "quincyinst.org", "responsiblestatecraft.org",
    "cnas.org", "belfercenter.org", "gulfif.org", "trendsresearch.org",
    "rasanah-iiis.org", "thesoufancenter.org", "iif.com",
    "kpler.com", "vortexa.com", "energyintel.com", "bourseandbazaar.org", "amwaj.media",
]

def is_report_source(src):
    s = (src or "").lower()
    if any(h in s for h in _REPORT_SUBS):
        return True
    return any(rx.search(s) for rx in _REPORT_REGEXES)

# 심층 보고서 판별: '발행처(source 이름 또는 원발행처 도메인)가 실제 연구기관·국제기구·컨설팅펌'인 경우만 인정.
# 뉴스 매체가 보고서를 인용·소개한 기사(제목에 기관명이 들어가도)는 제외 → 뉴스성 나열 방지.
# 재게시 뉴스 매체(원문일과 어긋나는 피드 날짜) → 보고서 섹션에서 원천 제외
# (한국무역협회-KITA는 산업·공급망 분석 콘텐츠가 있어 사용자 요청으로 포함 유지)
REPORT_DENY = ["tradingkey", "이슈밸리", "issuevalley",
               # 통신사 속보를 재게시하는 채널(연구기관 자체 분석이 아님) — 사용자 요청으로 보고서 섹션에서 제외
               "데일리머니", "theconnectmoney", "connectmoney"]
# 이 섹션은 '중동 정세·이란 전쟁과 그 영향(에너지·산업·공급망·경제)' 심층분석 전용.
# 중동 국가명이 들어가도 조세·비자·행정·스포츠 등 정세와 무관한 주제는 제목 키워드로 원천 배제(오탑재 방지).
REPORT_EXCLUDE = ("최저한세", "농축 도입", "취업 비자", "취업비자", "비자에 범죄", "범죄경력증명",
                  "월드컵", "관광객", "축구", "기업 규정 준수", "규정 준수 이력", "등록 서비스",
                  "이력 조회 서비스")

# 보고서 발행처 중 '사업 주체'(순수 분석기관이 아니라 국내 운영·조달·PR 공지도 함께 쏟아내는 공기업·수출지원기관).
# 이들에는 강한 제목 게이트를 적용 — 카타르·중동 관련성 또는 시장분석 어휘가 있을 때만 보고서로 인정.
_OPERATIONAL_REPORT_SRC = ("가스공사", "kogas", "석유공사", "knoc", "kotra", "무역투자24", "무역관")
# 중동 국가명이 들어가도 '정세·전쟁·에너지시장'이 아니면 보고서 아님(디지털·AI·관광·스포츠·문화 등 주제).
# 단, 정세·안보·에너지 신호가 함께 있으면 유지(아래 _REPORT_ONTOPIC_SIGNAL로 예외).
_REPORT_OFFTOPIC_THEME = ("ai 활용", "ai 도입", "인공지능", "디지털 전환", "디지털전환", "스마트시티",
                          "스타트업", "관광", "여행", "스포츠", "월드컵", "올림픽", "문화유산", "미술",
                          "엔터테인먼트", "부동산", "박람회", "전시회", "패션", "요리", "축제", "게임")
_REPORT_ONTOPIC_SIGNAL = ["전쟁", "war", "안보", "security", "국방", "military", "군사", "제재",
                          "sanction", "외교", "diplom", "중재", "mediat", "분쟁", "conflict",
                          "공격", "attack", "미사일", "missile", "핵", "nuclear", "봉쇄", "호르무즈",
                          "hormuz", "정세", "지정학", "geopolit", "공급망", "supply chain"]
# 기사 아닌 섹션 랜딩·영상·라이브·뉴스브리핑 등은 '심층 보고서'가 아니므로 제외(검증 게이트)
_NON_REPORT_TITLE_PREFIX = ("video |", "watch |", "podcast |", "watch:", "video:", "live |", "live:",
                            "▣", "【", "[입찰", "[공고", "(사업취소)", "[모집", "[채용")
_NON_REPORT_TITLE_EXACT = {
    "middle east & africa", "middle east and africa", "middle east - the economist",
    "middle east", "war in the middle east", "the middle east",
    "iran - the economist", "iran", "israel - the economist", "israel",
    "gaza - the economist", "saudi arabia - the economist",
}
# 뉴스 다이제스트·속보성 제목 패턴(연구기관 심층 보고서엔 거의 없음) → 뉴스성 나열 방지
_NON_REPORT_TITLE_SUBSTR = (
    "world in brief", "the world in brief", "catch up:", "catch-up:", "morning briefing",
    "evening briefing", "daily briefing", "week ahead", "weekly roundup", "news roundup",
    "live blog", "as it happened", "live updates", "breaking:", "what to know",
    # 한국 기관 사이트가 통신사 속보를 그대로 퍼온 '단편 뉴스'(KEEI 소통>에너지 주요소식 게시판 등)
    "주요뉴스", "에너지 주요소식",
    # 보고서가 아닌 행사·공고·입찰·모집(KOTRA 무역투자24 사업안내 등)
    "입찰공고", "무역사절단", "수요포럼", "판촉전", "설명회", "상담회", "전시회",
    "참가기업 모집", "참가업체 모집", "참가 기업 모집", "참가신청", "바이어 상담",
    # 공기업 사내 행정·인사·행사 뉴스(가스공사·석유공사 등) — 분석 보고서가 아님
    "감사업무", "업무협약", "협약 체결", "협약식", "양해각서 체결", "mou 체결",
    "인사 발령", "임원 인사", "정기인사", "채용 공고", "신규 채용", "신입 채용",
    "준공식", "기공식", "착공식", "간담회 개최", "취임", "이·취임", "위촉", "표창", "봉사활동", "창립기념",
    # 공기업 조달·물품·시설 공지 및 국가정보 포털(보고서 아님) — 가스공사 입찰/구매/책자, KOTRA 무역투자24 등
    "무역투자24", "지정장소", "책자제작", "책자 제작", "재공고", "물품구매", "물품 구매",
    "구매규격", "구매 규격", "규격서", "시방서", "納品", "납품",
)

# 한국어 통신사 속보·시황단신 헤드라인 형태(연구기관 '분석·보고서'가 아님) → 보고서 섹션에서 원천 배제.
# 시황단신은 대개 '국제유가/환율/뉴욕증시/코스피, …' 로 시작하거나 '(종합)'으로 끝남.
_KO_WIRE_PREFIXES = ("국제유가", "환율", "뉴욕증시", "코스피", "코스닥", "원/달러", "뉴욕유가", "국제금값", "원유선물")
def _mostly_arabic(s):
    """제목이 사실상 아랍(페르시아)어 문자로 이뤄졌는지 — 한국·영어 페이지에서 제외 판정용."""
    letters = [c for c in (s or "") if c.isalpha()]
    if not letters:
        return False
    ar = sum(1 for c in letters if 0x0600 <= ord(c) <= 0x06FF or 0x0750 <= ord(c) <= 0x077F
             or 0xFB50 <= ord(c) <= 0xFDFF or 0xFE70 <= ord(c) <= 0xFEFF)
    return ar >= max(3, len(letters) * 0.5)

def _looks_ko_wire_news(title):
    t = (title or "").strip()
    if not t:
        return False
    # '국제유가, …' '환율, …' 처럼 지표명 뒤 쉼표로 시작하는 시황단신(쉼표 앞 토막이 지표명)
    if "," in t:
        head = t.split(",", 1)[0].replace(" ", "")
        if head in _KO_WIRE_PREFIXES:
            return True
    # 연합뉴스 등 '(종합)'·'(종합2보)' 속보 마감표기
    if re.search(r"\(종합\d*\)\s*$", t):
        return True
    return False

# 보고서 주제 판정 — 짧은 한글 지명(도하·가자·오만)은 '주도하다/유도하다/돌아가자/오만하다' 등에
# 부분일치하는 오탐이 잦아, 이 세 개만 한글 음절 경계 검사로 처리(영문 doha/gaza/oman은 그대로 부분일치).
_AMBIG_KO = ("도하", "가자", "오만")
_AMBIG_RE = re.compile(r"(?<![가-힣])(?:도하|가자|오만)")
# 다른 영어 단어에 내포되기 쉬운 짧은 키워드(Gulfstream⊃gulf·menace⊃mena·midfielder⊃idf)는 앞뒤 경계로만.
_KW_EXACT = {"gulf", "mena", "idf"}


def _kw_matcher(kws):
    r"""관련성 키워드 매칭 정규식 — 영문 영숫자는 앞 단어경계 + 접미 허용(\b…\w*: Kuwaiti·Iranian·Israelis 포함,
    앞 경계로 woman⊃oman·Miranda⊃iran 차단), 단 _KW_EXACT(gulf·mena·idf)는 앞뒤 경계로 Gulfstream·menace 오탐 차단.
    한글 모호어(도하·가자·오만)는 앞 음절경계(주도하다·돌아가자·오만하다 방지), 그 외(공백·기호·아랍/페르시아어)는 부분일치."""
    pats = []
    for k in kws:
        if re.fullmatch(r"[a-z0-9]+", k):
            if k in _KW_EXACT:
                pats.append(r"\b" + re.escape(k) + r"\b")
            else:
                pats.append(r"\b" + re.escape(k) + r"\w*")
        elif k in _AMBIG_KO:
            pats.append(r"(?<![가-힣])" + re.escape(k))
        else:
            pats.append(re.escape(k))
    return re.compile("|".join(pats), re.I)


QATAR_RE = _kw_matcher(QATAR_KW)
MIDEAST_RE = _kw_matcher(MIDEAST_KW)


def _is_operational_report_src(src, shref=""):
    """발행처가 '사업 주체'(가스공사·석유공사·KOTRA 등)인지 — 강한 제목 게이트 적용 대상."""
    s = ((src or "") + " " + (shref or "")).lower()
    return any(h in s for h in _OPERATIONAL_REPORT_SRC)

def _report_topic_ok(title, operational=False):
    # '석유화학'(석유화학 산업)에서 '석유' 부분일치로 유가 주제 오탐되는 것 차단
    # (중동 석유화학은 국가명으로 별도 통과하므로 여기서 마스킹해도 누락 없음).
    base = (title or "").replace("석유화학", "")
    s = base + " "
    q = [k for k in QATAR_KW if k not in _AMBIG_KO]
    me = [k for k in MIDEAST_KW if k not in _AMBIG_KO]
    geo = has(s, q) or has(s, me) or bool(_AMBIG_RE.search(base))
    if operational:
        # 사업 주체: 카타르·중동 관련성 '또는' 시장분석 어휘가 있을 때만 인정
        #  → lng·천연가스 같은 일반 에너지어만 든 국내 운영·조달·PR 공지는 배제.
        return geo or has(s, ENERGY_ANALYSIS_KW)
    return geo or has(s, ENERGY_KW)

def _report_display_href(x):
    """보고서 행의 실제 클릭 href.

    보고서 목록은 회차마다 누적(수백~천 단위)되는데, 링크의 대부분이 구글뉴스 RSS 래퍼
    (news.google.com/rss/articles/CBMi…, 불투명 포맷)다. 이 래퍼는 시간이 지나면
    리다이렉트가 깨져 클릭 시 '연결 안 됨'이 되고, batchexecute 디코딩도 프로덕션에서
    사실상 실패한다(위 _GNEWS 주석 참고). 따라서:
      · 연구기관 게시판 등 '실제 원문 URL'이면 그대로 사용(가장 정확),
      · 구글뉴스 래퍼면 제목(+출처)으로 만든 구글 검색 URL로 대체 → 원문에 안정적으로 도달.
    검색 URL은 브라우저 표준 검색이라 래퍼처럼 만료·차단되지 않는다."""
    link = (x.get("link") or "").strip()
    if link and "news.google.com" not in link and "/rss/articles/" not in link:
        return link
    import urllib.parse as _up
    q = (x.get("title") or "").strip()
    src = (x.get("source") or "").strip()
    if src and src.lower() not in q.lower():
        q = (q + " " + src).strip()
    if q:
        return "https://www.google.com/search?q=" + _up.quote_plus(q)
    return x.get("shref") or link


def looks_report(title, src, shref=""):
    # 0) 재게시 애그리게이터·뉴스 매체·비(非)기사 페이지는 원천 제외
    _s = ((src or "") + " " + (shref or "")).lower()
    if any(b in _s for b in REPORT_DENY):
        return False
    # KITA: 무역뉴스 재게시(www.kita.net·한국무역협회-KITA.NET)는 제외하되,
    #       국제무역통상연구원(iit)·소부장 공급망센터의 '보고서'는 허용(사용자 요청).
    if "kita.net" in _s and not ("iit.kita.net" in _s or "국제무역통상연구원" in _s or "공급망" in _s):
        return False
    _tl = (title or "").strip().lower()
    # 중동 정세와 무관한 조세·비자·행정·스포츠 주제(중동 국가명만 걸린 오탑재) 제외
    if any(x in (title or "") for x in REPORT_EXCLUDE):
        return False
    if _tl.startswith(_NON_REPORT_TITLE_PREFIX) or _tl in _NON_REPORT_TITLE_EXACT:
        return False
    if any(p in _tl for p in _NON_REPORT_TITLE_SUBSTR):
        return False
    # 한국어 통신사 시황단신·속보 헤드라인(연구기관 심층 분석·보고서가 아님)
    if _looks_ko_wire_news(title):
        return False
    # 물품 구매·입찰 공고(예: '… (20세트)', '… 10개') — 보고서가 아님
    if re.search(r"\(\s*\d+\s*(?:세트|개|대|식|매|건|ea)\s*\)", (title or ""), re.I):
        return False
    # 기관이 언론 기고·방송출연을 재게시한 항목([중앙일보]…, [Arirang TV]…)은 자체 보고서가 아님
    if re.match(r"^\s*\[[^\]]*(?:tv|일보|신문|뉴스|방송|헤럴드|타임스|times|post|journal|아리랑|arirang)", _tl):
        return False
    # EMERiCs: 분석성 콘텐츠([이슈트렌드]·[이슈인포그래픽]·[전문가오피니언] 등)만 인정, 단순 국가뉴스 브리핑은 제외
    if "emerics" in _s and not any(k in title for k in
            ("[이슈트렌드]", "[이슈인포그래픽]", "[전문가오피니언]", "[이슈분석]", "[동향세미나]", "[전문가칼럼]", "[이슈인사이트]")):
        return False
    # 국가명만 걸린 정세-무관 주제(AI·디지털 전환·관광·스포츠·문화 등)는 제외 —
    # 단, 정세·안보·에너지시장 신호가 함께 있으면 유지(오차단 방지).
    if any(x in _tl for x in _REPORT_OFFTOPIC_THEME) and not (
            has(title, _REPORT_ONTOPIC_SIGNAL) or has(title, ENERGY_ANALYSIS_KW)):
        return False
    # 1) 발행처(이름 또는 도메인)가 연구기관/국제기구/컨설팅펌이어야 함(뉴스 매체는 원천 배제)
    if not (is_report_source(src) or _domain_is_report(shref)):
        return False
    # 2) 중동·카타르 주제(또는 유가·원유·LNG 등 에너지시장)와 연관되어야 함.
    #    '사업 주체'(가스공사·석유공사·KOTRA 등)에는 강한 게이트 — 카타르·중동 관련성 또는 시장분석
    #    어휘가 있을 때만 인정(국내 운영·조달·PR 공지 배제). 순수 연구기관은 종전 기준(에너지 포함) 유지.
    if not _report_topic_ok(title, operational=_is_operational_report_src(src, shref)):
        return False
    return True


# 보고서 후보 AI 2차 검증 on/off (오류·미가동 시 fail-open: 아무것도 제외하지 않음)
REPORT_AI_VERIFY = True

def _ai_filter_reports(cands):
    """보고서 후보를 AI로 2차 검증 — '단순 속보·뉴스'라고 확실한 항목의 인덱스 집합(DROP)만 반환.
    보수적: 조금이라도 분석·전망·심층이면 유지. LLM 미가동·오류·파싱실패 시 빈 집합(전부 유지)."""
    if not REPORT_AI_VERIFY or not cands:
        return set()
    try:
        lines = "\n".join(f"{i}. [{(c.get('source') or '')[:40]}] {(c.get('title') or '')[:160]}"
                          for i, c in enumerate(cands))
        prompt = (
            "아래는 '중동 정세 심층 분석·보고서' 섹션 후보 목록이다(발행처는 연구기관·국제기구·컨설팅펌·주요 분석매체). "
            "이 섹션의 주제 범위는 **중동 정세·이란 전쟁, 그리고 그 여파(에너지·유가·원유·LNG, 산업·공급망, 경제·통상 충격, 지정학·안보)**로 한정된다. "
            "각 항목에 대해 다음 중 하나라도 해당하면 DROP 하라: "
            "(A) 공기업·수출지원기관의 국내 운영·조달·행정·PR 공지(예: 가스공사·석유공사의 설비·물품 구매·입찰·"
            "지정장소·책자제작·인프라 확충 홍보, KOTRA 무역투자24 국가정보 포털 페이지 등) — 분석 보고서가 아님, 또는 "
            "(B) 단순 속보·데일리 시황단신·헤드라인 나열 등 분석이 아닌 뉴스, 또는 "
            "(C) 주제 무관 — 중동 국가명이 들어가도 조세·비자·행정서비스·중앙은행 일상공지·스포츠·관광·"
            "AI/디지털 전환·문화·엔터테인먼트 등 '중동 정세/이란 전쟁/그 산업·공급망·에너지 여파'와 실질적 관련이 없는 항목. "
            "분석·전망·심층이면서 주제 범위에 관련되면 절대 DROP 하지 마라(보수적 유지). "
            "오직 JSON만 출력: {\"drop\":[번호,...]} (없으면 {\"drop\":[]}).\n\n[후보]\n" + lines
        )
        out = gemini_generate(prompt, True)
        if not out:
            return set()
        data = json.loads(out)
        drop = data.get("drop", []) if isinstance(data, dict) else []
        res = set()
        for i in drop:
            try:
                res.add(int(i))
            except Exception:
                pass
        if res:
            _diag(f"report ai-verify dropped {len(res)}/{len(cands)}")
        return res
    except Exception as ex:
        _diag(f"report ai-verify skipped: {ex}")
        return set()


# ══════════════════ 유관기관·연구소 '자체 사이트' 직접 수집(구글뉴스 미의존) ══════════════════
# 링크모음의 국내외 연구기관·컨설팅펌은 심층 보고서가 구글뉴스에 잘 색인되지 않아(뉴스 게시판만 잡힘)
# 각 기관의 발간물 게시판/피드를 직접 받아 중동·에너지 주제만 걸러 등재한다.
#   type="es"   : eGovframe board.es/gallery.es 리스트(act=view 링크 + 발행일)
#   type="html" : 기타 기관 게시판(범용 파서: 링크 텍스트+같은 행 날짜, 날짜 없는 행은 제외)
#   type="rss"  : 표준 RSS/Atom 피드(feedparser)
# base 도메인은 REPORT_DOMAINS에 있어야 재적재 시 looks_report(도메인 판별)를 통과함.
# ※ KOTRA(dream.kotra.or.kr)·EIEC 해외자료 등 완전 JS 렌더 페이지는 직접 파싱 불가 →
#   기존 구글뉴스 site: 경로로 계속 수집(looks_report 통과분만 등재).
_INST_UA = "Mozilla/5.0 (compatible; MediaMonitor/1.0; +https://github.com)"
INSTITUTION_RECENT_DAYS = 180     # 기관 직접수집: 유지기간과 동일하게 넉넉히(연구기관 게시판은 회차당 소스별 상한으로 홍수 방지)
INSTITUTION_PER_SOURCE_MAX = 15   # 기관 직접수집: 회차당 소스별 상한(게시판 목록에 보이는 중동관련 발간물은 최대한 수용)

INSTITUTION_BOARDS = [
    # ── 국내: eGov '.es' 발간물 게시판(직접 파싱 신뢰도 높음) ──
    {"name": "에너지경제연구원(KEEI)", "region": "korea", "type": "es",
     "url": "https://www.keei.re.kr/board.es?mid=a10103020000&bid=0014", "base": "https://www.keei.re.kr"},   # 세계에너지시장 인사이트
    {"name": "에너지경제연구원(KEEI)", "region": "korea", "type": "es",
     "url": "https://www.keei.re.kr/board.es?bid=0001&cg_code=C03&mid=a10101040000", "base": "https://www.keei.re.kr"},  # 이슈리포트
    {"name": "대외경제정책연구원(KIEP)", "region": "korea", "type": "es",
     "url": "https://www.kiep.go.kr/gallery.es?mid=a10102040000&bid=0005", "base": "https://www.kiep.go.kr"},   # 기초·현안자료
    {"name": "대외경제정책연구원(KIEP)", "region": "korea", "type": "es",
     "url": "https://www.kiep.go.kr/gallery.es?mid=a10102020000&bid=0003", "base": "https://www.kiep.go.kr"},   # 오늘의 세계경제
    # ── 국내: 기타 발간물 게시판(범용 HTML 파서, 날짜 필수) ──
    {"name": "국제금융센터(KCIF)", "region": "korea", "type": "html",
     "url": "https://www.kcif.or.kr/analysis/analysisList", "base": "https://www.kcif.or.kr"},
    {"name": "KDI 한국개발연구원", "region": "korea", "type": "html",
     "url": "https://www.kdi.re.kr/research/reportList", "base": "https://www.kdi.re.kr"},
    # (EIEC domesticList는 목록 행에 제목+출처+날짜가 뒤섞여 제목이 지저분해 직접수집 제외 — 바로가기 칩은 유지)
    {"name": "산업연구원(KIET)", "region": "korea", "type": "html",
     "url": "https://www.kiet.re.kr/research/reportList", "base": "https://www.kiet.re.kr"},
    {"name": "자본시장연구원(KCMI)", "region": "korea", "type": "html",
     "url": "https://www.kcmi.re.kr/report/report_list", "base": "https://www.kcmi.re.kr"},
    {"name": "세종연구소", "region": "korea", "type": "html",
     "url": "https://www.sejong.org/web/boad/1/egolist.php?bd=1", "base": "https://www.sejong.org"},
    {"name": "현대경제연구원(HRI)", "region": "korea", "type": "html",
     "url": "https://www.hri.co.kr/kor/report", "base": "https://www.hri.co.kr", "href_has": "/report/view/"},
    {"name": "딜로이트 안진", "region": "korea", "type": "html",
     "url": "https://www.deloitte.com/kr/ko/our-thinking/deloitte-insights.html",
     "base": "https://www.deloitte.com", "href_has": "/kr/ko/", "date_optional": True},
    # 무역협회 국제무역통상연구원(IIT) — 무역뉴스는 제외하고 '보고서'만(트레이드 브리프·포커스) + 소부장 공급망센터
    {"name": "무역협회 국제무역통상연구원(IIT)", "region": "korea", "type": "kita",
     "url": "https://www.kita.net/researchTrade/report/tradeBrief/tradeBriefList.do",
     "base": "https://www.kita.net", "detail": "/researchTrade/report/tradeBrief/tradeBriefDetail.do"},
    {"name": "무역협회 국제무역통상연구원(IIT)", "region": "korea", "type": "kita",
     "url": "https://www.kita.net/researchTrade/report/tradeFocus/tradeFocusList.do",
     "base": "https://www.kita.net", "detail": "/researchTrade/report/tradeFocus/tradeFocusDetail.do"},
    {"name": "무역협회 소부장·공급망분석센터", "region": "korea", "type": "kita",
     "url": "https://www.kita.net/researchTrade/globalSupplyChain/globalSupplyChainList.do",
     "base": "https://www.kita.net", "detail": "/researchTrade/globalSupplyChain/globalSupplyChainDetail.do"},
    # ── 해외: 싱크탱크·에너지 인텔리전스 RSS(중동·에너지 항목만 주제필터 통과) ──
    {"name": "Atlantic Council", "region": "overseas", "type": "rss",
     "url": "https://www.atlanticcouncil.org/category/blogs/menasource/feed/", "base": "https://www.atlanticcouncil.org"},
    {"name": "ECFR", "region": "overseas", "type": "rss",
     "url": "https://ecfr.eu/feed/", "base": "https://ecfr.eu"},
    {"name": "International Crisis Group", "region": "overseas", "type": "rss",
     "url": "https://www.crisisgroup.org/rss.xml", "base": "https://www.crisisgroup.org"},
    {"name": "Oxford Institute for Energy Studies", "region": "overseas", "type": "rss",
     "url": "https://www.oxfordenergy.org/publications/feed/", "base": "https://www.oxfordenergy.org"},
    {"name": "US EIA", "region": "overseas", "type": "rss",
     "url": "https://www.eia.gov/rss/todayinenergy.xml", "base": "https://www.eia.gov"},
    {"name": "Chatham House", "region": "overseas", "type": "rss",
     "url": "https://www.chathamhouse.org/path/whatsnew.xml", "base": "https://www.chathamhouse.org"},
    {"name": "Foreign Affairs", "region": "overseas", "type": "rss",
     "url": "https://www.foreignaffairs.com/rss.xml", "base": "https://www.foreignaffairs.com"},
    {"name": "Foreign Policy", "region": "overseas", "type": "rss",
     "url": "https://foreignpolicy.com/feed/", "base": "https://foreignpolicy.com"},
    {"name": "Al Jazeera Centre for Studies", "region": "overseas", "type": "rss",
     "url": "https://studies.aljazeera.net/en/rss.xml", "base": "https://studies.aljazeera.net"},   # 영문판(한국 독자용)
    # 카타르 알아티야 재단 연구보고서 게시판 직접수집 — 구글뉴스 미색인 기관이라 자체 페이지에서 포착.
    #   보고서 원문은 media-uploads/reports/*.pdf 로 게시 → 해당 링크만 수집(제목 주제필터가 에너지·중동만 통과).
    #   샌드박스는 외부접속 차단이라 실제 파싱은 GitHub Actions에서 검증됨. 실패 시 예외처리로 조용히 스킵.
    {"name": "The Al-Attiyah Foundation", "region": "overseas", "type": "html",
     "url": "https://www.abhafoundation.org/reports-rr", "base": "https://www.abhafoundation.org",
     "href_has": "media-uploads/reports", "date_optional": True},
]

# 리스트가 아닌 '단건'으로 반드시 등재할 핵심 보고서(게시판이 JS/세션 리다이렉트로 직접 수집이 안 되는 경우).
INSTITUTION_ARTICLES = [
    {"name": "국립외교원 외교안보연구소(IFANS)", "region": "korea",
     "title": "봉쇄 이후의 호르무즈 해협: 항로 관리와 통항비용의 국제법",
     "url": "https://www.ifans.go.kr/knda/ifans/kor/pblct/PblctView.do?pblctDtaSn=14829&menuCl=P07&clCode=P07&koreanEngSe=KOR",
     "base": "https://www.ifans.go.kr", "date": "2026-08-04"},
    # 카타르 알아티야 재단(에너지·지속가능성 싱크탱크) 특별보고서 — 자체 사이트·링크드인에만 게시돼
    # 구글뉴스/검색에 색인되지 않아 키워드·site: 수집에서 누락. 핵심 주제(호르무즈·에너지·경제)라 단건 고정.
    # 링크는 연구보고서 목록 페이지(항상 유효)로 연결 — 게시판 자동수집(아래 BOARDS)이 정상화되면 원문 PDF로 승격.
    {"name": "The Al-Attiyah Foundation", "region": "overseas",
     "title": "Strait but Narrow: The Energy and Economic Impact of the Hormuz Crisis",
     "url": "https://bit.ly/4gqTIXw",   # 재단이 게시한 이 보고서 전용 단축링크(원문 PDF로 연결). 목록 페이지가 아닌 보고서 직접 연결.
     "base": "https://www.abhafoundation.org", "date": "2026-08-26"},
]

def _inst_http_get(url):
    """기관 사이트 직접 GET(일부 정부 사이트 인증서 이슈 대비 검증 완화). utf-8→euc-kr 폴백."""
    ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, headers={"User-Agent": _INST_UA})
    with urllib.request.urlopen(req, timeout=FEED_TIMEOUT, context=ctx) as r:
        raw = r.read()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("euc-kr", "replace")

def _inst_date(s):
    m = re.search(r"(20\d\d)[.\-/](\d{1,2})[.\-/](\d{1,2})", s or "")
    if not m:
        return None
    try:
        return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), 12, tzinfo=timezone.utc)
    except Exception:
        return None

_MONTH_NAMES = {"january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
                "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
                "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9,
                "sept": 9, "oct": 10, "nov": 11, "dec": 12}
def _parse_any_date(s):
    s = (s or "").strip()
    m = re.search(r"(20\d\d)[.\-/](\d{1,2})[.\-/](\d{1,2})", s)          # 2026-05-29 / 2026.05.29
    if m:
        try: return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), 12, tzinfo=timezone.utc)
        except Exception: pass
    m = re.search(r"(\d{1,2})\s+([A-Za-z]{3,9})\.?\s+(20\d\d)", s)        # 29 May 2026
    if m and m.group(2).lower() in _MONTH_NAMES:
        try: return datetime(int(m.group(3)), _MONTH_NAMES[m.group(2).lower()], int(m.group(1)), 12, tzinfo=timezone.utc)
        except Exception: pass
    m = re.search(r"([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(20\d\d)", s)      # May 29, 2026
    if m and m.group(1).lower() in _MONTH_NAMES:
        try: return datetime(int(m.group(3)), _MONTH_NAMES[m.group(1).lower()], int(m.group(2)), 12, tzinfo=timezone.utc)
        except Exception: pass
    return None

def _detail_date(url):
    """목록에 발간일이 없는 사이트(딜로이트 등)는 상세 페이지의 JSON-LD·메타에서 발간일을 보강."""
    try:
        h = _inst_http_get(url)
    except Exception:
        return None
    for pat in (r'"datePublished"\s*:\s*"([^"]+)"',
                r'(?:og:published_time|article:published_time)"[^>]+content="([^"]+)"',
                r'content="([^"]+)"[^>]+(?:property|name)="(?:article:published_time|og:published_time)"',
                r'(?:발간일|게시일|작성일)[^0-9]{0,10}(20\d\d[.\-/]\d{1,2}[.\-/]\d{1,2})'):
        m = re.search(pat, h, re.I)
        if m:
            dt = _parse_any_date(m.group(1))
            if dt:
                return dt
    return None

def _clean_row_title(raw):
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw or ""))).strip()

def _parse_es_list(html_text, page_url):
    """eGov 게시판 리스트에서 (제목, 원문URL, 발행일문자열) 목록 추출.
    항목을 <li>(없으면 <tr>) 블록 단위로 나눠 act=view 링크·제목과 같은 블록의 날짜를 짝지음."""
    out, seen = [], set()
    blocks = re.split(r"(?i)<li\b", html_text)
    if len(blocks) < 3:
        blocks = re.split(r"(?i)<tr\b", html_text)
    for b in blocks:
        m = re.search(r'href="([^"]*act=view[^"]*)"[^>]*>(.*?)</a>', b, re.S | re.I)
        if not m:
            continue
        title = _clean_row_title(m.group(2))
        if len(title) < 6 or title in ("다음", "이전", "목록"):
            continue
        dm = re.search(r"20\d\d[.\-/]\d{1,2}[.\-/]\d{1,2}", b)
        url = urljoin(page_url, m.group(1))     # 상대링크(./ , 쿼리)도 목록 페이지 기준으로 정확히 해석
        if url.lower() in seen:
            continue
        seen.add(url.lower())
        out.append((title, url, dm.group(0) if dm else ""))
    return out

# 앞머리 분류 꼬리표만 제거([경제주평]·[현안과 과제] 등) — 단, 숫자가 든 대괄호([8.7]·[24-24])는
# 데일리 시황 다이제스트 식별자이므로 보존(뒤의 _INST_DIGEST_RE 필터가 걸러내도록).
_TITLE_PREFIX_RE = re.compile(r"^\s*(연구보고서|보고서|리포트|이슈리포트)?\s*(경제|산업|금융|경영|국제)?\s*\[[^\]0-9]{1,24}\]\s*")
def _attr(attrs, name):
    m = re.search(name + r'\s*=\s*"([^"]*)"', attrs or "", re.I)
    return html.unescape(m.group(1)).strip() if m else ""

def _parse_html_list(html_text, page_url, href_has=None, date_optional=False):
    """범용 게시판 파서 — 각 <a> 앵커에서 상세링크·제목·발행일(앵커 주변 구간)을 추출.
    제목은 aria-label > 내부 <img alt> > 정리한 링크텍스트 순으로 취득(사이트별 마크업 차이 흡수).
    href_has: 해당 문자열이 들어간 상세링크만(예: '/report/view/'). date_optional: 목록에 날짜가 없는 사이트 허용."""
    out, seen = [], set()
    for m in re.finditer(r"<a\b([^>]*)>(.*?)</a>", html_text, re.S | re.I):
        attrs, inner = m.group(1), m.group(2)
        href = _attr(attrs, "href")
        if not href:
            continue
        if href_has:
            if href_has not in href:
                continue
        elif not re.search(r"\d", href):                     # href 지정 없으면 숫자 id 있는 상세링크만
            continue
        title = _attr(attrs, "aria-label")
        if not title:
            am = re.search(r'<img[^>]+alt="([^"]+)"', inner, re.I)
            title = html.unescape(am.group(1)).strip() if am else _clean_row_title(inner)
        title = _TITLE_PREFIX_RE.sub("", title).strip()
        if len(title) < 10 or title in ("다음", "이전", "목록", "more", "자세히", "바로가기"):
            continue
        s = max(0, m.start() - 150); e = min(len(html_text), m.end() + 260)
        dm = re.search(r"20\d\d[.\-/]\d{1,2}[.\-/]\d{1,2}", html_text[s:e])
        if not dm and not date_optional:                     # 날짜 없는 행은 내비·목차로 보고 제외
            continue
        url = urljoin(page_url, href)                         # 상대링크(./reportView 등)를 목록 URL 기준으로 정확히 해석
        if url.lower() in seen:
            continue
        seen.add(url.lower())
        out.append((title, url, dm.group(0) if dm else ""))
    return out

def _parse_kita_list(html_text, base, detail_path):
    """KITA(무역협회) 보고서 리스트 전용 — 상세링크가 href가 아니라 onclick=goDetailPage('id')이므로.
    제목=앵커 title 속성, 발행일='등록일 YYYY.MM.DD' 또는 제목 앞 '[YYYY.MM.DD]', 상세=GET ?no=id."""
    out, seen = [], set()
    matches = list(re.finditer(r"goDetailPage\('(\d+)'[^)]*\)[^>]*title=\"([^\"]+)\"", html_text))
    for idx, m in enumerate(matches):
        rid = m.group(1)
        if rid in seen:
            continue
        title = _clean_row_title(m.group(2))
        end = matches[idx + 1].start() if idx + 1 < len(matches) else m.end() + 2500   # 다음 행 제목 전까지가 이 행
        dm = re.search(r"등록일</i>\s*(20\d\d\.\d{1,2}\.\d{1,2})", html_text[m.end():end])
        ds = dm.group(1) if dm else ""
        if not ds:
            dm2 = re.search(r"\[(20\d\d\.\d{1,2}\.\d{1,2})\]", title)
            ds = dm2.group(1) if dm2 else ""
        title = re.sub(r"^\[20\d\d\.\d{1,2}\.\d{1,2}\]\s*", "", title).strip()   # 소부장 제목 앞 날짜꼬리표 제거
        if len(title) < 8:
            continue
        seen.add(rid)
        out.append((title, base.rstrip("/") + detail_path + "?no=" + rid, ds))
    return out

# 기관 자체 일일 뉴스브리핑·시황 다이제스트(예: '[8.7] …')는 심층 보고서가 아니므로 제외
_INST_DIGEST_RE = re.compile(r"^\s*\[?\d{1,2}\.\d{1,2}(\.\d{1,4})?\]?\s")

def fetch_institution_reports(now_utc):
    """INSTITUTION_BOARDS·INSTITUTION_ARTICLES를 병렬로 받아 중동·에너지 주제 보고서만 item으로 반환."""
    floor = REPORT_FLOOR_DATE           # 개전일(2/28) 이후 발행분만, 상한 없이 전부 허용
    def _topic_ok(t):
        return _report_topic_ok(t)
    def _mk(t, lk, dt, name, region, base):
        return {"title": t, "link": lk, "source": name, "dt": dt,
                "qatar": has(t + " ", QATAR_KW), "desc": "", "korean": bool(HANGUL_RE.search(t)),
                "shref": base, "report": True, "region": region}
    def _one(cfg):
        res = []
        try:
            typ = cfg.get("type", "es"); base = cfg.get("base", ""); name = cfg["name"]
            region = cfg.get("region", "overseas")
            rows = []
            if typ == "rss":
                d = feedparser.parse(cfg["url"], agent=_INST_UA)
                for e in (d.entries or [])[:40]:
                    rows.append((clean_title((e.get("title") or "").strip()),
                                 (e.get("link") or "").strip(), entry_time(e)))
            elif typ == "kita":
                for t, u, ds in _parse_kita_list(_inst_http_get(cfg["url"]), base, cfg["detail"]):
                    rows.append((t, u, _inst_date(ds)))
            elif typ == "html":
                do = cfg.get("date_optional", False)
                _dc = 0
                for t, u, ds in _parse_html_list(_inst_http_get(cfg["url"]), cfg["url"],
                                                 href_has=cfg.get("href_has"), date_optional=do):
                    dt = _inst_date(ds)
                    if dt is None and do and _report_topic_ok(t) and _dc < 10:
                        dt = _detail_date(u); _dc += 1     # 목록에 날짜 없는 사이트: 상세페이지에서 발간일 보강(주제통과분만)
                    rows.append((t, u, dt))
            else:
                for t, u, ds in _parse_es_list(_inst_http_get(cfg["url"]), cfg["url"]):
                    rows.append((t, u, _inst_date(ds)))
            for t, lk, dt in rows:
                if not t or not lk.lower().startswith(("http://", "https://")):
                    continue
                if not _topic_ok(t) or _looks_ko_wire_news(t) or _INST_DIGEST_RE.match(t):
                    continue
                if dt is None:
                    dt = now_utc                       # 날짜 미확인(주로 rss 일부) → 이번 회차 시각
                if dt < floor or dt > now_utc + timedelta(days=1):
                    continue
                res.append(_mk(t, lk, dt, name, region, base))
        except Exception as ex:
            print(f"[warn] institution fetch failed {cfg.get('name')}: {ex}")
        res.sort(key=lambda r: r["dt"], reverse=True)     # 소스별 최신순 정렬 후 상한 적용
        return res[:INSTITUTION_PER_SOURCE_MAX]
    out = []
    if INSTITUTION_BOARDS:
        with ThreadPoolExecutor(max_workers=8) as ex:
            for r in ex.map(_one, INSTITUTION_BOARDS):
                out.extend(r)
    # 단건 필수 보고서(게시판 직접수집 불가분) 등재
    for a in INSTITUTION_ARTICLES:
        dt = _inst_date(a.get("date")) or now_utc
        if dt >= floor:
            out.append(_mk(a["title"], a["url"], dt, a["name"], a.get("region", "overseas"), a.get("base", "")))
    return out


def _report_key(link):
    """보고서 중복제거 키.
    - 구글뉴스 RSS: 경로(article id)가 식별자, 쿼리(oc=)는 노이즈 → 경로만.
    - eGov·기관 게시판(.es/.do 등): 글 식별자가 쿼리스트링(list_no·pblctDtaSn 등)에 있어
      '?' 앞만 쓰면 서로 다른 글이 한 키로 뭉개짐 → 전체 URL을 키로 사용."""
    l = (link or "").lower()
    base = l.split("?")[0]
    if "news.google" in l or "/rss/articles/" in l:
        return base
    if "?" in l and re.search(r"(list_no|pblctdtasn|pnttsn|dataidx|nttid|bid=|mid=|idx=|seq=|sn=|no=)", l):
        return l
    return base


def collect(win_start_utc, now_utc, when_days=2):
    items, seen = [], set()
    feeds = []
    # 직접 RSS 피드를 '맨 앞'에 둔다 — 제목 기준 dedup은 '먼저 본 것'이 이기므로(first-seen-wins),
    #   직접피드(원문 URL)를 구글뉴스 쿼리(래퍼 URL)보다 먼저 처리해 같은 기사면 원문 URL이 살아남게 함.
    for name, url in DIRECT_FEEDS: feeds.append(("en", name, url))
    for q in Q_QATAR_EN: feeds.append(("en", q, gnews_url(q, "en", when_days)))
    for q in Q_QATAR_KO: feeds.append(("ko", q, gnews_url(q, "ko", when_days)))
    for q in Q_MIDEAST_EN: feeds.append(("en", q, gnews_url(q, "en", when_days)))
    for q in Q_MIDEAST_KO: feeds.append(("ko", q, gnews_url(q, "ko", when_days)))
    # 링크모음의 전 언론매체를 매 회차 site: 조준으로 직접 모니터링(카타르 현지=폭넓게, 해외·역내=중동주제, 국내=국문 중동주제)
    for dom in QATAR_LOCAL_SITES:
        feeds.append(("en", f"[qa]{dom}", gnews_url(f"site:{dom}", "en", when_days)))
    # 카타르 정부 동향 영문판 확실 확보 — 현지 영문 1차매체(QNA/Gulf Times/Peninsula/Tribune)를 정부 키워드로 조준
    for dom in QATAR_GOV_EN_SITES:
        feeds.append(("en", f"[qagov]{dom}", gnews_url(f"site:{dom} {QATAR_GOV_QUERY_EN}", "en", when_days)))
    for dom in FOREIGN_MEDIA_SITES:
        feeds.append(("en", f"[m]{dom}", gnews_url(f"site:{dom} {MEDIA_TOPIC}", "en", when_days)))
    for dom in KOREA_MEDIA_SITES:
        feeds.append(("ko", f"[kr]{dom}", gnews_url(f"site:{dom} {MEDIA_TOPIC_KO}", "ko", when_days)))
    # 네이버 뉴스 '카타르'/'중동' 검색 결과(네이버 도메인 조준)
    for q in Q_NAVER_KO:
        for dom in NAVER_NEWS_DOMAINS:
            feeds.append(("ko", f"[naver]{q}", gnews_url(f"{q} site:{dom}", "ko", when_days)))
    # 보고서 조회기간: 개전일(REPORT_FLOOR_DATE)까지 닿도록 동적 확장 — 기존 120일 고정이라 개전(2/28) 이전이 안 잡혔음.
    report_days = min(400, max(REPORT_QUERY_DAYS, (now_utc - REPORT_FLOOR_DATE).days + 7))
    for q in Q_REPORTS_KO: feeds.append(("ko", q, gnews_url(q, "ko", report_days)))
    for q in Q_REPORTS_EN: feeds.append(("en", q, gnews_url(q, "en", report_days)))
    # 한국 기관 자체 발간물: 기관 도메인을 site: 로 직접 조준(중동·유가·카타르 주제만 통과)
    for dom in KO_REPORT_SITE_DOMAINS:
        feeds.append(("ko", f"[site]{dom}", gnews_url(f"site:{dom}", "ko", report_days)))
    # 해외 신규 핵심 보고서 기관: 도메인 site: 직접 조준(하단 주제·보고서 필터가 중동·에너지만 통과)
    for dom in EN_REPORT_SITE_DOMAINS:
        feeds.append(("en", f"[rsite]{dom}", gnews_url(f"site:{dom}", "en", report_days)))
    # (DIRECT_FEEDS는 맨 앞에서 이미 추가됨 — 원문 URL이 dedup에서 우선)
    # 아랍어·페르시아어 네이티브 원문(카타르 현지·중동 아랍어 / 이란 당사국 페르시아어)
    for q in Q_QATAR_AR:  feeds.append(("ar", q, gnews_url(q, "ar", when_days)))
    for q in Q_MIDEAST_AR: feeds.append(("ar", q, gnews_url(q, "ar", when_days)))
    for dom in AR_LOCAL_SITES: feeds.append(("ar", f"[ar]{dom}", gnews_url(f"site:{dom}", "ar", when_days)))
    for q in Q_IRAN_FA:   feeds.append(("fa", q, gnews_url(q, "fa", when_days)))
    for dom in FA_IRAN_SITES: feeds.append(("fa", f"[fa]{dom}", gnews_url(f"site:{dom}", "fa", when_days)))

    def _fetch(job):
        lang, label, url = job
        try:
            return (lang, label, feedparser.parse(url))
        except Exception as ex:
            print(f"[warn] feed failed {url}: {ex}")
            return (lang, label, None)

    socket.setdefaulttimeout(FEED_TIMEOUT)   # 피드 수집 동안엔 더 짧은 타임아웃 적용
    try:
        with ThreadPoolExecutor(max_workers=16) as _ex:   # 피드 병렬 수집(매체 수 많아도 빠르게)
            fetched = list(_ex.map(_fetch, feeds))
    finally:
        socket.setdefaulttimeout(90)   # 피드 수집 종료 후 기본 타임아웃 복원(LLM 호출 여유)
    # 결과 처리(단일 스레드 — dedup/append 안전)
    for lang, label, d in fetched:
        if d is None:
            continue
        for e in d.entries:
            title = clean_title(e.get("title", "").strip())
            link = e.get("link", "").strip()
            if not title or not link:
                continue
            if not link.lower().startswith(("http://", "https://")):   # 안전: http/https 링크만 허용(javascript:/data: 등 차단)
                continue
            src = source_of(e, label)
            if blocked_source(src):          # 취합/비정식/해외발 소스 제외
                continue
            sd = e.get("source")             # 구글뉴스 <source url="원발행처">
            shref = ""
            if isinstance(sd, dict):
                shref = sd.get("href", "") or sd.get("url", "") or ""
            elif sd is not None:
                shref = getattr(sd, "href", "") or ""
            desc = clean_desc(e.get("summary", ""))
            # 관련성 판정용 텍스트: 요약 끝에 붙는 매체명(src)을 제거해 'The Peninsula Qatar'·'Qatar News Agency'
            #   같은 매체명 속 지명(Qatar/Doha)에 의한 오탐을 막는다(카타르 종합지의 국제·스포츠 잡뉴스 유입 차단).
            #   키워드는 단어경계로 매칭(oman⊂woman 등 방지). 표시용 desc/text는 원본 유지.
            rel = title + " " + desc
            if src:
                rel = re.sub(re.escape(src), " ", rel, flags=re.I)   # 제목·요약 모두에서 매체명 제거(제목에 '| Gulf Times' 등 잔존 대응)
            is_qatar = bool(QATAR_RE.search(rel))
            report = looks_report(title, src, shref)
            if not is_qatar and not MIDEAST_RE.search(rel) and not report:
                continue
            dt = entry_time(e)
            if dt is None or dt > now_utc + timedelta(minutes=5):
                continue
            # 일반 기사: 이번 창(window)만. 보고서: 창 밖이라도 최근 REPORT_PERSIST_DAYS(약 6월~)까지 허용.
            lo = win_start_utc
            if report:
                lo = min(win_start_utc, now_utc - timedelta(days=REPORT_PERSIST_DAYS))
            if dt < lo:
                continue
            key = link.split("?")[0].lower()
            tkey = "".join(title.lower().split())[:60]
            if key in seen or tkey in seen:
                continue
            seen.add(key); seen.add(tkey)
            kor = bool(HANGUL_RE.search(title))
            items.append({"title": title, "link": link, "source": src, "dt": dt,
                          "qatar": is_qatar, "desc": desc, "korean": kor, "shref": shref,
                          "report": report, "region": source_region(src, kor)})
    # ── 유관기관·연구소 자체 사이트 직접 수집분 병합(구글뉴스 미의존) — list_no 보존 키로 중복 제거 ──
    for it in fetch_institution_reports(now_utc):
        rk = _report_key(it["link"])
        tkey = "".join(it["title"].lower().split())[:60]
        if rk in seen or tkey in seen:
            continue
        seen.add(rk); seen.add(tkey)
        items.append(it)
    items.sort(key=lambda x: x["dt"], reverse=True)
    return items


# ───────────────────── LLM 키 라우팅 ─────────────────────
# 키는 어느 시크릿 슬롯(GEMINI_API_KEY/GROQ_API_KEY/LLM_API_KEY/GH_MODELS_TOKEN)에 넣어도
# 접두어로 자동 판별해 알맞은 엔진에 사용.
#   Claude API: "sk-ant-..."  |  OpenRouter: "sk-or-..."  |  Groq: "gsk_..."
#   Gemini: "AQ..."/"AIza..."  |  GitHub 토큰: "ghs_/ghp_/github_pat_..."
def _all_keys():
    return [k for k in (os.environ.get("LLM_API_KEY", "").strip(),
                        os.environ.get("GH_MODELS_TOKEN", "").strip(),
                        os.environ.get("GROQ_API_KEY", "").strip(),
                        os.environ.get("GEMINI_API_KEY", "").strip()) if k]

def _anthropic_key():
    for k in _all_keys():
        if k.startswith("sk-ant-"):
            return k
    return ""

def _openrouter_key():
    for k in _all_keys():
        if k.startswith("sk-or-"):
            return k
    return ""

def _gh_token():
    # GH_MODELS_TOKEN 슬롯에 값이 있으면(예: Actions 내장 GITHUB_TOKEN=ghs_...) 그대로 사용.
    direct = os.environ.get("GH_MODELS_TOKEN", "").strip()
    if direct:
        return direct
    # 그 외 슬롯에 GitHub PAT가 들어있으면 접두어로 인식.
    for k in _all_keys():
        if k.startswith("github_pat_") or k.startswith("ghp_") or k.startswith("ghs_"):
            return k
    return ""

def _groq_key():
    for k in _all_keys():
        if k.startswith("gsk_"):
            return k
    return ""

def _gemini_key():
    for k in _all_keys():
        if k.startswith("AQ") or k.startswith("AIza"):
            return k
    return ""


# 진단 메시지(요약 실패 시 사이트에 표시 → 원인 파악용). msg=상세(로그·비공개), public=페이지 노출용(제공사 에러본문 등 미포함)
LLM_DIAG = []
def _diag(msg, public=None):
    print(msg)
    msg = public if public is not None else msg
    if len(LLM_DIAG) < 8:
        LLM_DIAG.append(msg)


def _extract_json(txt):
    """LLM 응답에서 JSON 객체만 추출(코드펜스 제거 + 최외곽 {..} 슬라이스). 프리필 미지원 모델 대응."""
    t = (txt or "").strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\s*", "", t)
        t = re.sub(r"\s*```$", "", t).strip()
    i, j = t.find("{"), t.rfind("}")
    if i != -1 and j != -1 and j > i:
        t = t[i:j + 1]
    t = re.sub(r",(\s*[}\]])", r"\1", t)   # 배열/객체 후행 콤마 제거(LLM JSON 오류 대비)
    return t


# ───────────────────── Claude API (Anthropic·최우선·최고 품질) ─────────────────────
def anthropic_call(model, prompt, json_mode):
    key = _anthropic_key()
    if not key:
        return None
    url = "https://api.anthropic.com/v1/messages"
    # 주의: 일부 최신 모델(예: Sonnet 5)은 temperature·assistant 프리필을 거부(400)하고, freeform JSON 신뢰도가 낮음.
    #  → JSON은 tool_use(구조화 출력)로 강제해 항상 유효한 JSON을 받고, 서술형은 text 블록을 추출. max_tokens는 여유 있게.
    msgs = [{"role": "user", "content": prompt}]
    payload = {"model": model, "max_tokens": 16000, "messages": msgs}
    if json_mode:
        # 스키마를 특정 키("issues")로 고정하면, 다른 최상위 키를 기대하는 호출
        #  (translate_gov→"t", gemini_qatar_gov→"gov", offtopic→"offtopic", 보고서필터→"drop" 등)이
        #  전부 {"issues":…}만 받아 조용히 파싱 실패 → 원문 유지되는 버그가 있었다.
        #  → 프롬프트가 지정한 형식을 그대로 담도록 범용 object 스키마로 강제(키 고정 제거).
        payload["tools"] = [{
            "name": "emit_result",
            "description": "프롬프트가 지시한 형식의 결과 JSON 객체를 그대로 반환한다.",
            "input_schema": {"type": "object", "additionalProperties": True},
        }]
        payload["tool_choice"] = {"type": "tool", "name": "emit_result"}
    body = json.dumps(payload).encode("utf-8")
    for attempt in range(3):
        req = urllib.request.Request(
            url, data=body,
            headers={"content-type": "application/json", "x-api-key": key,
                     "anthropic-version": "2023-06-01"})
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                data = json.loads(r.read().decode("utf-8"))
            blocks = data.get("content") or []
            if json_mode:
                # tool_use 블록의 input(검증된 JSON 객체)을 그대로 직렬화 반환 → 항상 유효한 JSON
                for b in blocks:
                    if isinstance(b, dict) and b.get("type") == "tool_use" and isinstance(b.get("input"), dict):
                        return json.dumps(b["input"], ensure_ascii=False)
                # 폴백: tool_use 없으면 text에서 추출 시도
                for b in blocks:
                    if isinstance(b, dict) and b.get("type") == "text" and b.get("text"):
                        return _extract_json(b["text"])
                _diag(f"[warn] claude {model} no tool_use/text"); return None
            # 서술형: 첫 text 블록
            txt = ""
            for b in blocks:
                if isinstance(b, dict) and b.get("type") == "text" and b.get("text"):
                    txt = b["text"]; break
            if not txt:
                for b in blocks:
                    if isinstance(b, dict) and b.get("text"):
                        txt = b["text"]; break
            txt = (txt or "").strip()
            if not txt:
                _diag(f"[warn] claude {model} empty/nontext content"); return None
            return txt
        except urllib.error.HTTPError as ex:
            try:
                eb = ex.read().decode("utf-8", "ignore")[:200]
            except Exception:
                eb = ""
            if ex.code == 429:
                _diag(f"[warn] claude {model} 429, retry {attempt+1}/3")
                time.sleep(5 * (attempt + 1)); continue
            _diag(f"[warn] claude {model} HTTP {ex.code} {eb}", public=f"[warn] claude {model} HTTP {ex.code}"); return None
        except Exception as ex:
            _diag(f"[warn] claude {model} failed: {ex}"); return None
    return None


# ───────────────────── OpenRouter (무료 모델·OpenAI 호환) ─────────────────────
def openrouter_call(model, prompt, json_mode):
    key = _openrouter_key()
    if not key:
        return None
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.3,
        "max_tokens": 2048,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    body = json.dumps(payload).encode("utf-8")
    for attempt in range(3):
        req = urllib.request.Request(
            OR_ENDPOINT, data=body,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}",
                     "HTTP-Referer": "https://kotradoha.github.io/qatar-media-monitor/",
                     "X-Title": "Qatar Media Monitor"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = json.loads(r.read().decode("utf-8"))
            return data["choices"][0]["message"]["content"].strip()
        except urllib.error.HTTPError as ex:
            try:
                eb = ex.read().decode("utf-8", "ignore")[:160]
            except Exception:
                eb = ""
            if ex.code == 429:
                _diag(f"[warn] openrouter {model} 429, retry {attempt+1}/3")
                time.sleep(4 * (attempt + 1)); continue
            _diag(f"[warn] openrouter {model} HTTP {ex.code} {eb}", public=f"[warn] openrouter {model} HTTP {ex.code}"); return None
        except Exception as ex:
            _diag(f"[warn] openrouter {model} failed: {ex}"); return None
    return None


# ───────────────────── GitHub Models (폴백·서비스 종료 진행중) ─────────────────────
# 엔드포인트/모델ID 포맷이 시점마다 달라 여러 조합을 순차 시도.
GH_ENDPOINTS = [
    "https://models.github.ai/inference/chat/completions",
    "https://models.inference.ai.azure.com/chat/completions",
]

def _gh_model_variants(model):
    # "openai/gpt-4o-mini" ↔ "gpt-4o-mini" 양쪽 포맷 모두 시도
    v = [model]
    if "/" in model:
        v.append(model.split("/", 1)[1])
    else:
        v.append("openai/" + model)
    return v

def github_models_call(model, prompt, json_mode):
    key = _gh_token()
    if not key:
        return None
    for endpoint in GH_ENDPOINTS:
        for mid in _gh_model_variants(model):
            payload = {
                "model": mid,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.3,
                "max_tokens": 2048,
            }
            if json_mode:
                payload["response_format"] = {"type": "json_object"}
            body = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                endpoint, data=body,
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    data = json.loads(r.read().decode("utf-8"))
                return data["choices"][0]["message"]["content"].strip()
            except urllib.error.HTTPError as ex:
                try:
                    errbody = ex.read().decode("utf-8", "ignore")[:200]
                except Exception:
                    errbody = ""
                host = endpoint.split("/")[2]
                _diag(f"[warn] ghmodels {mid}@{host} HTTP {ex.code} {errbody}", public=f"[warn] ghmodels {mid}@{host} HTTP {ex.code}")
                if ex.code == 429:
                    time.sleep(4);
            except Exception as ex:
                _diag(f"[warn] ghmodels {mid} failed: {ex}")
    return None


# ───────────────────── Gemini (사안별/폴백) ─────────────────────
def gemini_call(model, prompt, json_mode):
    key = _gemini_key()
    if not key:
        return None
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    cfg = {"temperature": 0.3, "maxOutputTokens": 2048}
    if json_mode:
        cfg["responseMimeType"] = "application/json"
    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}], "generationConfig": cfg}).encode("utf-8")
    for attempt in range(3):
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = json.loads(r.read().decode("utf-8"))
            return data["candidates"][0]["content"]["parts"][0]["text"].strip()
        except urllib.error.HTTPError as ex:
            if ex.code == 429:                     # 한도 초과 → 잠깐 쉬고 재시도
                print(f"[warn] {model} 429, retry {attempt+1}/3")
                time.sleep(6 * (attempt + 1)); continue
            _diag(f"[warn] gemini {model} HTTP {ex.code}"); return None
        except Exception as ex:
            _diag(f"[warn] gemini {model} failed: {ex}"); return None
    _diag(f"[warn] gemini {model} 429(한도)")
    return None


def groq_call(model, prompt, json_mode):
    key = _groq_key()
    if not key:
        return None
    url = "https://api.groq.com/openai/v1/chat/completions"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.3,
        "max_tokens": 2048,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    body = json.dumps(payload).encode("utf-8")
    for attempt in range(3):
        req = urllib.request.Request(
            url, data=body,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = json.loads(r.read().decode("utf-8"))
            return data["choices"][0]["message"]["content"].strip()
        except urllib.error.HTTPError as ex:
            if ex.code == 429:
                print(f"[warn] groq {model} 429, retry {attempt+1}/3")
                time.sleep(4 * (attempt + 1)); continue
            _diag(f"[warn] groq {model} HTTP {ex.code}"); return None
        except Exception as ex:
            _diag(f"[warn] groq {model} failed: {ex}"); return None
    return None


def gemini_generate(prompt, json_mode):
    # 1순위: Claude API(최고 품질·카타르 지원·소액).
    for m in ANTHROPIC_MODELS:
        out = anthropic_call(m, prompt, json_mode)
        if out:
            print(f"[info] summary ok via claude:{m}")
            return out
    # 2순위: OpenRouter(무료).
    for m in OR_MODELS:
        out = openrouter_call(m, prompt, json_mode)
        if out:
            print(f"[info] summary ok via openrouter:{m}")
            return out
    # 3순위: Groq(무료).
    for m in GROQ_MODELS:
        out = groq_call(m, prompt, json_mode)
        if out:
            print(f"[info] summary ok via groq:{m}")
            return out
    # 4순위: Gemini(리전 무료 한도 잡히면).
    for m in GEMINI_MODELS:
        out = gemini_call(m, prompt, json_mode)
        if out:
            print(f"[info] summary ok via gemini:{m}")
            return out
    # 5순위: GitHub Models(서비스 종료 진행중 — 최후).
    for m in GH_MODELS:
        out = github_models_call(m, prompt, json_mode)
        if out:
            print(f"[info] summary ok via ghmodels:{m}")
            return out
    return None


def gemini_offtopic_links(items, win_label):
    """전체 기사 목록 AI 주제 필터 — '카타르 국익 관점의 중동 정세'와 무관한 기사의 link 집합을 반환.
    제목만 배치로 판정(요약 생성 아님 → 가벼움). 실패·무키·파싱오류 시 빈 집합(안전: 필터만 건너뛰고 발행은 그대로).
    엔진은 gemini_generate 라우팅(Claude 우선)을 그대로 사용."""
    if not items:
        return set()
    off = set()
    CHUNK = 250
    for s in range(0, len(items), CHUNK):
        chunk = items[s:s + CHUNK]
        try:
            lines = [f"{i}\t({x.get('source', '')}) {(x.get('title') or '')[:150]}" for i, x in enumerate(chunk)]
            prompt = (
                "당신은 주카타르대사관 상황실의 기사 분류 담당입니다. 아래 [기사 목록](번호<TAB>(매체) 제목)에서 "
                "'카타르의 국익·안보·경제에 유의미한 중동 정세'와 무관한 기사만 골라내세요.\n"
                "【관련=유지】이스라엘·이란·미국 전쟁/충돌, 호르무즈 해협, 가자·팔레스타인, 걸프·역내 안보, "
                "카타르의 중재·외교, 후티·예멘·홍해, 에너지·유가·LNG(정세 영향), 역내 군사·외교·제재·핵협상, "
                "사우디·UAE·튀르키예 등 역내국 안보·외교, 카타르 정부의 정세 관련 동향.\n"
                "【무관=제거】스포츠, 문화·예술·연예, 과학·의학·기술 연구, 날씨, 광고·판촉·관광·생활정보, "
                "언론인 예찬 등 순수 국내 선전, 중동과 지리적으로 무관한 타지역 사건(우크라이나·미국 국내정치·경제, "
                "유럽·아시아·아프리카·중남미 등 — 단 중동 정세와 직접 연관되는 맥락이면 유지).\n"
                "**애매하면 반드시 '유지'로 하세요(오제거 방지). 외교·경제협력·군사·제재·핵·에너지는 유지 쪽으로.**\n"
                "**특히 카타르 정부·지도부·국영기관(국왕(Emir)·총리·외교부·국방부·내무부·정부커뮤니케이션실(GCO)·"
                "카타르에너지·국영통신(QNA) 등)의 발언·조치·동향 기사는 정세 관련성이 다소 애매해도 반드시 '유지'하세요 "
                "— 카타르 정부 동향 섹션이 이 풀에서 만들어지므로 여기서 빠지면 정부 동향이 누락됩니다.**\n"
                '무관으로 판정한 기사 번호만 JSON으로 답하세요. 형식: {"offtopic":[번호,...]} (무관 없으면 {"offtopic":[]}).\n\n'
                "[기사 목록]\n" + "\n".join(lines)
            )
            resp = gemini_generate(prompt, True)
            if not resp:
                continue
            data = json.loads(_extract_json(resp))
            idxs = data.get("offtopic", []) if isinstance(data, dict) else []
            for i in idxs:
                if isinstance(i, int) and 0 <= i < len(chunk):
                    off.add(chunk[i]["link"])
        except Exception as e:
            try:
                LLM_DIAG.append(f"offtopic filter skip: {e}")
            except Exception:
                pass
    return off


def gemini_issues(pool, win_label, weekly=False):
    if not pool:
        return None
    lines = []
    for i, x in enumerate(pool):
        reg = {"qatar": "[카타르현지]", "iran": "[이란매체]", "korea": "[국내]", "overseas": "[해외]"}[x["region"]]
        qt = "(카타르관련)" if x["qatar"] else ""
        d = x["dt"].astimezone(TZ).strftime("%m/%d %H:%M")
        desc = (x["desc"] or "")[:DESC_MAX]
        lines.append(f"{i}: {reg}{qt} ({x['source']}, {d}) {x['title']} :: {desc}")
    scope = ("아래 [기사 목록]은 지난 한 주(약 7일)치입니다. 한 주간의 흐름을 종합해 "
             if weekly else "아래 [기사 목록]을 읽고 이 갱신 주기의 내용을 ")
    weekly_flow = (
        "【주간 종합·흐름 재구성 — 주간 보고 전용(가장 중요)】 이 보고는 특정 시점의 스냅숏(일일 보고)이 아니라 "
        "**지난 한 주 전체를 관통하는 큰 흐름을 재구성**하는 주간 종합입니다. 개별 기사·시점을 단순 나열·집계하지 말고, 한 주의 맥락과 인과를 엮으세요.\n"
        "① 먼저 한 주간 **반복적으로 등장하며 이번 주를 규정한 핵심 키워드·쟁점·행위자**(예: 특정 휴전·핵협상 국면, 공습·교전 라운드, 국제유가 추세, 호르무즈·홍해 긴장, 카타르의 중재 역할 등)를 추출하세요.\n"
        "② 이를 중심으로 사안을 묶어, 각 사안이 **주 초반→중반→후반으로 어떻게 시작되어 전개·전환·격화/완화·귀결됐는지 시간 순 '흐름'이 드러나게** 서술하세요. "
        "즉 각 summary 항목은 단발 사실이 아니라 그 사안이 한 주 동안 **어떻게 변화·진전됐는지의 경과**를 담되, 반드시 구체적 날짜·수치·전환점을 명시하세요"
        "(예: '주 초 ~로 시작 → 중반 ~로 확대·격화 → 주말 ~로 완화/봉합', '유가는 주 초 배럴당 ~달러에서 ~ 여파로 주중 ~달러까지 상승 후 주말 ~로 조정' 등). 원문에 없는 사실·수치는 창작 금지.\n"
        "③ 결과적으로 '이번 한 주 중동 정세가 카타르의 국익·안보·에너지·물류·외교 관점에서 어떻게 흘러갔는가'가 이 요약만으로 한눈에·조리 있게 읽혀야 합니다. "
        "흐름·경과를 담아야 하므로 summary 항목 수는 사안당 **3~5개까지 허용**하며, 각 항목은 (일일보다) 다소 길어도 좋으나 개조식·명사형 종결은 유지하세요.\n"
        if weekly else "")
    prompt = (
        "당신은 주카타르대사관 상황실 분석관입니다. " + scope + weekly_flow +
        "【모니터링 주제 범위】 이 브리핑의 주제는 '카타르의 국익·안보·경제에 유의미한 중동 정세'입니다. "
        "즉 이스라엘·이란·걸프 무력충돌 및 공습·교전 동향, 외교·중재(특히 카타르의 중재 역할), "
        "호르무즈·홍해 등 해상안전·물류, 국제유가·LNG·에너지, 경제·통상·투자, 항공·교민 안전의 관점에서 "
        "의미 있는 사안만 다룹니다.\n"
        "【사안으로 만들지 말 것(주제 밖)】 정책·전략·안보·경제 함의가 없는 순수 인도적 사연·난민 개인사·미담/르포, "
        "날씨·기상, 스포츠, 연예·문화·생활, 단순 지역 사건사고, 종교 일반 등은 사안으로 뽑지 마세요. "
        "다만 이런 소재라도 카타르 국익·에너지·안보·물류·외교에 직접 연결되면 포함합니다"
        "(예: 가자 휴전 협상·카타르 중재는 '외교·중재' 사안으로 포함하되, 개별 난민의 생활고 미담은 제외).\n"
        "【최우선 감지(반드시)】 카타르 본토·시설·기지(예: 알우데이드)·영공·해역·인원이 직접 공격·피격·미사일/드론 침범을 당했거나 "
        "카타르 내 피해(사상·시설 파손·폭발·정전·통신/항공 마비 등)가 발생한 정황이 기사에 조금이라도 있으면 **절대 누락하지 마세요.** "
        "무엇이·어디를·언제·피해규모(사상자·피해 정도)·현재 상태를 구체적으로 명시하되(정보가 단편적이면 '확인 중'으로라도 반드시 다룸), "
        "**표현 방식은 두 가지 중 택1**: ①카타르 피격·피해가 그 자체로 독립적 사안이면 **최상단 사안**으로 뽑고, "
        "②카타르 피격·피해가 더 큰 사안(예: 미·이란 확전, 호르무즈 위기)의 일부로 맥락상 그 안에 들어가는 것이 자연스러우면 **별도 사안으로 빼지 말고 그 사안의 `qatar_impact` 필드**에 카타르 피해 상세(무엇·어디·언제·피해규모·현재 상태)를 담으세요"
        "(이 필드는 화면에서 해당 이슈 안의 '※ 카타르 영향·피해' 별도 박스로 강조 표시됨). 카타르 직접 피해 정황이 없으면 qatar_impact는 비워 두세요.\n"
        "핵심 판별 기준: 가자·이스라엘·이란 등 소재라도 ①카타르가 실제로 역할·조치를 했거나(중재·성명·정상외교·지원·군사·에너지 등), "
        "②카타르가 공격·공습을 당하거나 카타르의 안보·영공·경제·에너지·항공·교민 안전이 직접 영향받거나, "
        "③사안이 중동 무력충돌·에너지·물류·경제 등 정세의 실질 전개일 때 포함하세요. "
        "'카타르 매체에 실렸다'는 사실만으로는 관련성이 생기지 않습니다 — 카타르의 역할도 없고 정세·에너지·경제 함의도 없는 기사는 제외하세요.\n"
        "【중동·역내 밖 사건은 제외(중요)】 이 브리핑은 '중동·역내(카타르·이란·이스라엘·미국-이란 전쟁·걸프·레바논·홍해·호르무즈)' 정세만 다룹니다. "
        "**중동·역내와 지리적·주제적으로 무관한 타 지역 사건은 '드론·보안·폭발·항공' 등 키워드가 걸려도 절대 사안으로 뽑지 마세요** — "
        "예: 유럽·독일 등의 공항 보안사고·드론 소동, 우크라이나 전쟁, 타 대륙의 사건사고 등은 카타르나 중동 정세와 직접 연결되지 않으면 제외합니다. "
        "(요약에 '카타르 관련 직접 피해·연관 없음'이라고 적게 될 정도의 기사라면 애초에 사안이 아니므로 넣지 마세요.)\n"
        "관련성이 약한 기사는 억지로 사안으로 묶지 말고 제외하고, 애매하면 사안 수를 줄이세요 — 수량보다 정확도·논리성 우선.\n"
        "다만 카타르 국익·안보·에너지·물류·외교·정세에 유의미한 **중요 기사는 누락 없이 반드시 사안으로 포착**하고 그 핵심 내용을 요약에 충실히 반영하세요(사소·주변적 기사만 제외).\n"
        "'사안(issue)'별로 묶으세요. 개수는 그날 내용에 맞게 유연하게(보통 3~7개, 많으면 8개 이상, 정말 조용하면 1~2개). "
        "【유사 사안 통합】 같은 사건·동일 국면을 다룬 기사들은 출처·표현·보도 각도가 달라도 반드시 '하나의 사안'으로 통합하세요"
        "(예: '미·이스라엘의 이란 공습설'과 '이란의 보복 위협'이 같은 국면이면 한 사안으로 묶고, 각 전개는 그 사안의 summary 항목으로 정리). "
        "사실상 중복·인접한 국면을 여러 사안으로 쪼개지 말고, 반대로 본질이 다른 사안(예: 군사충돌 vs LNG 계약)은 분명히 분리하세요. "
        "묶을지 나눌지 애매하면, 카타르 국익 관점에서 '하나의 판단 단위'가 되는지를 기준으로 결정하세요.\n"
        "【교민·안전 소재 중복 금지】 미 대사관 출국·대피 권고, 여행경보, 교민 안전 우려 등 '안전·출국' 소재가 이미 상위 확전·위기 사안(예: 미·이란 확전) 안에 포함·서술돼 있으면 **별도의 '교민 안전 참고' 사안으로 또 만들지 마세요**(같은 사실 반복 금지 — 상위 사안에 흡수). "
        "'교민 안전·항공'을 **별도 사안으로 분리하는 것은 오직 한국 고유의 실행정보가 있을 때만** 허용합니다: 예) 한국 외교부·주카타르 대사관의 여행경보 발령·안전공지·대피 안내, 카타르 체류 교민 대상 조치, 카타르발/도하 경유 항공편 결항·변경 등. 이런 한국·카타르 특화 알맹이가 없으면 별도 사안화하지 말고 상위 사안 summary에 한 항목으로만 반영하세요.\n"
        "【다수 소스 종합】 카타르 현지·이란·역내·미국·유럽·글로벌·국내 등 다양한 매체가 대량 취합됩니다. 그만큼 "
        "**가장 중요·시급·파급력 큰 사안을 정확히 선별하고 우선순위를 매기는 것**과, **핵심 팩트·수치·구체 정황을 밀도 있게 담는 것**이 특히 중요합니다.\n"
        "【품질 기준】 요약은 반드시 **객관적·팩트 위주**로, 오직 **취합된 기사(제목·발췌) 내용에만 근거**해 작성하세요. "
        "확인된 사실과 수치만 사용하고 추측·과장·주관적 논평·창작은 금지하며(원문에 없는 내용·수치·전망을 지어내지 말 것), "
        "각 사안이 '무엇이 일어났고 카타르에 어떤 함의인지'가 요약만으로 드러나게 작성하세요.\n"
        "카테고리 예시: 전쟁·군사(공습·교전 추이) / 외교·중재 / 에너지·유가·LNG / "
        "물류·해상안전(홍해·수에즈·호르무즈) / 경제·통상 / 항공·교민안전.\n"
        "【사안 배열 순서】 기본적으로 위 모니터링 분야 순서, 즉 ①전쟁·군사 ②외교·중재 ③에너지·유가·LNG "
        "④물류·해상안전 ⑤경제·통상 ⑥항공·교민안전 의 순서를 가급적 따르되, 사안의 **시급성·중요성·파급효과**가 높은 사안을 "
        "그 순서보다 앞으로 유연하게 배치하세요. "
        "(예: 카타르항공 운항 차질 등 '항공·교민' 사안은 특별히 심각·시급하지 않는 한 뒤쪽에 배치.)\n"
        "【에너지·LNG·공급망 필수 사안화(최우선)】 카타르는 세계 최대 LNG 수출국이자 한국의 핵심 LNG·에너지 공급원이므로, "
        "다음에 관한 유의미한 기사가 하나라도 있으면 **반드시 '에너지·LNG·공급망'을 별도의 독립 사안으로 포착**하세요(군사·해상안전·확전 사안에 흡수·병합해 뭉개지 말 것): "
        "①카타르 LNG 생산능력·수출·라스라판 등 시설·LNG 수송선(호르무즈 통항 포함)·불가항력·증산/확장 계획, "
        "②국제유가(브렌트·WTI)·천연가스·나프타 등 에너지 가격 급변, "
        "③이에 따른 한국 영향 — 산업통상자원부 등 정부의 수급 점검·대응, 국내 정유·석유화학·가스 등 산업·원가·수출 영향, 공급망·프로젝트 리스크. "
        "이는 주카타르대사관·KOTRA의 핵심 관심사로, 관련 기사가 있으면 상위권 우선순위 사안으로 반드시 다루고 핵심 수치(생산능력 비중·기간, 유가 가격·변동폭, 물동량 등)를 요약에 충실히 담으세요.\n"
        "【정보원 우선순위·편향 방지】 중동 정세는 **사건 당사국 매체(카타르 현지·이란·이스라엘·걸프)와 CNN·Reuters·AP·AFP·Bloomberg·BBC·Al Jazeera·이란 국영매체(Press TV/Tasnim/Mehr/IRNA) 등 국제 1차·속보 매체가 원(原)보도처**인 경우가 대부분입니다. "
        "**미국이 어떻다·이란이 어떻다·중동에서 무슨 일이 있었다 류의 국제 현안은 그 당사국·현지·국제 통신사가 가장 먼저·정확히 보도**하며, "
        "**한국 언론(연합뉴스·YTN·KBS·MBC·SBS·조선·중앙·동아 등)은 이들 외신을 전재·인용하는 2차(전달) 매체인 경우가 많습니다.** "
        "따라서 사안 선정·사실관계·요약 서술은 **1차 원보도처를 우선 근거**로 삼고, **한국 보도는 원출처가 없거나 한국 고유 관점(정부 대응·국내 산업·교민 영향)일 때만 보완적으로** 쓰세요. "
        "**동일한 사건·팩트를 다룰 때 목록에 현지·1차 원보도처가 있으면 그 원보도처를 먼저 근거·출처로** 쓰고, 한국 매체가 단순 전재이면 출처로 내세우지 마세요. "
        "**다만 한국 매체가 단순 전재가 아니라 독자적 시각·분석·논평(국내 영향 해석, 전문가 코멘트 등)을 담고 있으면 그 부분은 해당 매체를 명시해 인용해도 됩니다.** "
        "특히 **국내 언론이 같은 사안을 여러 건 전재하더라도 그 '기사 수량'을 사안의 중요도·상단 배치 근거로 삼지 말 것** "
        "— 중요도는 오직 사안의 실제 시급성·중요성·파급효과로 판단하세요.\n"
        "【한국 보도 내용 반드시 반영】 위 '1차·현지 우선'은 **출처·링크·매체명 표기**에 한한 원칙입니다. **이슈 선정과 요약 내용에는 한국 언론이 보도 중인 사안·정보도 반드시 포함**하세요 — 한국에서 활발히 다뤄지는 주제는 (전재라도) 누락하지 말고 이슈로 포착하고, **한국 정부·외교부 대응, 교민 안전·대피 안내, 국내 산업·에너지 안보 영향, 한국 관련 언급** 등 한국에서 중요한 관점·정보는 요약에 충실히 담으세요(관련 [국내] 기사를 ids에 포함). 대사관은 '현지에서 무슨 일이 일어나는가'와 함께 '한국에서 무엇이 어떻게 보도·논의되는가'를 모두 알아야 합니다.\n"
        "각 사안 필드: theme(사안명, 앞에 이모지 1개 권장. "
        "단, 사안이 '카타르 교민 안전' 또는 '항공 운영'을 다루되 교민이 직접 알아야 할 실질적·행동가능한 "
        "안전 경보·항공 운항 변동 정보가 아니라 배경·정황 참고 수준이면 사안명 맨 끝에 ' 참고'를 붙일 것"
        "(예: '카타르 내 교민 안전 및 항공 운영 참고')), "
        "summary(한국어 서술 항목의 **배열**. 항목 수는 2~4개로, 내용을 잘게 쪼개지 말 것. "
        "하나의 하위 사건·현상에 대한 원인·경과·결과·예상효과 등 서로 연관된 내용은 **한 항목으로 묶고**, 성격이 다른 내용은 항목을 나눠 구분. "
        "각 항목은 정부보고서식 개조식으로, 핵심 사실과 함께 **구체적 수치·규모·주체**(사상자·미사일/드론 수, 국제유가 가격·변동폭, 통항·피격 선박 수, 봉쇄·휴전 기간, 계약·금액·물동량, 지명·기관명 등)를 "
        "문장 안에 충실히 담아 **이 요약만으로 내부 보고가 될 수준**으로 작성. "
        + _SELFCONTAINED_RULE +
        "특히 원문(제목·발췌)에 등장하는 **날짜·기간·시각, 금액·비율·증감폭, 인원·수량, 지명·기관·인물명** 등 구체 팩트는 "
        "요약이라도 가능한 한 빠짐없이 반영해 최대한 상세하게 쓸 것(단, 원문에 없는 수치·사실은 절대 창작·추정하지 말 것). "
        "명사형 종결어미 '-함/-음/-됨/-임/-없음'으로 끝내고 서술체('-했다/-이다') 금지. "
        "**문두에 날짜(예: '7/31')를 붙이지 말 것**(커버 기간이 이미 명시됨). "
        "**'(현지시간)'·'(현지시각)'·'(한국시간)' 같은 막연한 시간대 표기를 불릿·문장 맨 앞에 단독으로 붙이지 말 것**"
        "(전쟁·공습·취소·합의 등 발표·결정의 시점이 중요하면 막연히 '현지시간'이라 쓰지 말고 **행위 주체(발표·결정한 인물·기관)가 있는 지역의 시간대와 구체적 날짜를 함께** 문장 안에 자연스럽게 녹일 것 — "
        "예: 트럼프·미국 정부 발표는 '미국시각 8월 1일 트럼프가 ~ 발표함', 이란 당국 발표는 '이란시각 8월 1일 새벽 ~'. "
        "원문(제목·발췌)에 있는 날짜만 쓰고, 원문에 없는 날짜·시각은 창작·추정 금지). "
        "'(기사 8·21)' 같은 기사 번호 표기, "
        "【매체명 표기 원칙 — 내용 우선】 **요약 본문에는 기본적으로 매체명을 넣지 말고 검증된 사실·수치만** 밀도 있게 서술하세요(보도 매체·원문은 우측 관련기사 목록에 이미 표시됨). "
        "여러 매체가 동일하게 보도한 사실일수록 매체명은 정보가치가 없으니 **절대 나열하지 마세요**(예: '(이스라엘타임스·KBS·경향신문 등)', '~라고 조선비즈가 보도함' 금지). "
        "특히 **'○○매체는/○○매체가 ~ 보도함/보도하는/보도했다'와 '○○ 등 국내 매체는 ~ 보도' 같은 '매체명+보도' 서술은 아래 4예외가 아니면 일체 금지**입니다"
        "(실제 금지 예: '뉴욕타임스는 쿠웨이트가 이란산 드론을 격추했다고 보도함', 'KBS 등 국내 매체는 ~ 계획 중이라고 보도함', 'news18 등은 ~ 표적 목록에 포함했다고 보도'). "
        "대신 **매체를 지우고 사실만 단정적으로** 서술하세요(예: '쿠웨이트가 이란산 드론을 격추한 것으로 확인됨', '미국이 ~ 공습을 계획 중인 것으로 알려짐'). 근거 매체는 우측 링크·↗칩에 이미 있으므로 본문에 다시 넣지 마세요. "
        "매체명은 **다음 네 경우에만** 밝힙니다: ①단독·독점 보도(누가·어떻게가 사실의 일부일 때, 예: '뉴욕타임스가 위성사진으로 ~ 확인함'), ②공식 입장·성명(매체가 아니라 발표 주체를 명시, 예: '이란 외무부', '카타르 국방부(QNA)', '쿠웨이트 국방부'), ③상반·미확인 주장(출처를 밝혀야 편향·진위가 드러날 때, 예: '이란 국영매체 주장'), ④신뢰도가 사안 판단에 결정적일 때. "
        "이 경우에도 반드시 **원(原)·현지·1차 매체**를 밝히고 한국 전재 매체는 쓰지 마세요. (사건의 주체·당사자인 기관·기업·정부·인물명은 매체명이 아니므로 당연히 그대로 서술.) "
        "【매체·기관명 원문 표기(음차 금지)】 요약에 매체·기관·인물의 고유명사를 쓸 때는 **한국어로 음차하지 말고 원문(영문·현지) 표기를 그대로** 쓰세요"
        "(예: '세파 뉴스' X → 'Sepah News', '제루살렘포스트' X → 'Jerusalem Post', '타스님' X → 'Tasnim', 'IRGC', 'Al Jazeera', 'Reuters', 'IRNA' 등. 단 '이란 외무부'·'카타르 국방부'처럼 기관을 뜻하는 일반명은 한국어로 자연스럽게 써도 됨). "
        "【교차확인 경고는 '단일 출처'일 때만】 '(교차확인 필요)'·'단독 보도' 같은 경고는 **그 주장이 [기사 목록]에서 오직 한 매체로만 뒷받침되고 다른 보도가 전혀 없을 때만** 붙이세요. "
        "같은 내용을 **둘 이상의 매체(국내 전재 포함)나 현지·국제 매체가 함께 보도**했으면 이미 교차확인된 것이므로 경고를 붙이지 마세요. "
        "또한 이미 '~라고 주장함/claims'처럼 귀속(attribution)해 서술했으면 미확인임이 문장에서 드러나므로, 다수 매체가 전한 사안에는 별도 경고를 달지 마세요. "
        "【단일 매체로 단정하기 전에 반드시 복수 매체 확인】 어떤 주장을 요약할 때, 그 주장이 정말 한 매체에만 있는지 [기사 목록] 전체(국내 전재·현지·국제 매체 모두)를 먼저 훑어보고 판단하세요. "
        "둘 이상의 매체가 같은 주장을 전했다면 특정 한 매체명을 괄호로 콕 집어 '출처'처럼 요약에 넣지 말고, 주체(예: 'IRGC가 … 주장함')로만 서술하세요"
        "(예: MQ-9 격추 주장을 Sepah News·Press TV·Fars·Mehr 등 여러 곳이 보도했다면 'IRGC(Sepah News)가'처럼 한 곳만 지목하지 말고 'IRGC가 … 주장함'으로 쓸 것). 매체별 링크는 우측 관련기사 ids로 제공하세요. "
        "예: ['이란 IRGC가 미군 호위 유조선 2척을 호르무즈서 타격해 승조원 3명 사망 주장, 이에 국제유가(브렌트)가 약 3% 올라 배럴당 90달러대에 진입함.', "
        "'튀르키예가 호르무즈 우회 육상 물류로를 3년 내 완공 목표로 검토 중이며, 한국 정부도 해협 안정 기여방안을 복수로 검토 중이나 미국의 구체 요청은 아직 없음.']), "
        "【현지어 소스는 영어 미커버 보완용】 관련기사(ids) 선정 시 우선순위는 영어·국제(및 국내 전재) 매체. 아랍어·페르시아어 등 현지어 기사는 같은 사안을 영어권이 이미 다뤘다면 굳이 넣지 마세요(중복 회피). "
        "다만 현지 매체에서 중요하게 다뤄지는 정세·정부동향인데 영어로 번역·보도되지 않아 누락될 위험이 있으면 반드시 그 현지어 원문을 ids에 포함하세요 — 현지어는 '영어가 놓친 것'을 메우는 누락 방지 안전장치입니다. "
        "ids(그 사안 관련 기사 id 정수 배열, 최대 30개), "
        "qatar_impact(선택. 이 사안 안에 카타르 본토·시설·영공·해역·인원의 직접 피격·피해가 포함될 때만, 그 카타르 피해 상세를 담는 한국어 서술 배열 1~3개 — 명사형 종결어미, 무엇·어디·언제·피해규모·현재 상태 구체 명시. 카타르 직접 피해가 없으면 빈 배열 []. "
        "**qatar_impact 본문에는 매체명·기사번호를 넣지 말 것**(근거 출처는 아래 qatar_impact_ids로 제공되어 화면에 ↗ 링크로 표시됨). "
        "단, 그 피해·위협 주장이 **단일·비정통 매체(예: 지역 밖 2차 매체) 단독 보도이고 1차·현지 정통 소스가 없으면** 본문 끝에 "
        "**그 보도한 단일 매체명을 밝혀** '(○○ 단독 보도, 교차확인 필요)' 형태로 붙일 것(○○에 실제 매체명을 넣으세요. 예: '(Jerusalem Post 단독 보도, 교차확인 필요)'. "
        "매체명은 **한국어로 음차하지 말고 원문 표기(영문 등) 그대로** 쓸 것(예: '제루살렘포스트' X → 'Jerusalem Post' O, 'Al Jazeera', 'Reuters' 등도 원문 그대로). "
        "가능하면 원·1차 매체명을, 매체명을 도저히 특정할 수 없을 때만 '(단일 매체 보도, 교차확인 필요)'로 표기)), "
        "qatar_impact_ids(qatar_impact를 뒷받침하는 기사 id 정수 배열. 반드시 ids에도 포함. 카타르 피해가 없으면 빈 배열 []).\n"
        "qatar_impact의 내용은 반드시 [기사 목록]의 기사로 뒷받침돼야 하며 그 id를 ids와 qatar_impact_ids 양쪽에 포함하세요.\n"
        "【요약↔링크 일치(필수·양방향)】 summary의 모든 문장·사실·주장·수치는 반드시 [기사 목록]의 특정 기사에 근거해야 하며, 그 근거 기사의 id를 **빠짐없이 그 사안의 ids에 포함**하세요. "
        "**독자는 요약(좌측)에 담긴 내용을 우측 관련기사에서 '더 자세히' 눌러 원문으로 확인하려 하므로, 요약의 각 항목·주장마다 그것을 다룬 기사가 ids에 최소 1건 이상 반드시 들어가야 합니다(링크 누락 금지).** "
        "특히 그 주장을 여러 매체가 보도했으면(예: 국내 여러 매체 + 현지·국제 매체) 그 기사들의 id를 **가능한 한 모두** ids에 넣어 독자가 여러 출처를 비교해 볼 수 있게 하세요. "
        "즉 아래 '연관 보도내역·링크'만으로 요약의 모든 내용을 검증할 수 있어야 합니다. "
        "**역으로, [기사 목록]의 어떤 기사로도 뒷받침되지 않는 내용(특정 매체가 무엇을 보도·분석했다는 서술 포함)은 요약에 절대 쓰지 말고 제외하세요.** "
        "링크로 뒷받침 못 하는 주장은 아무리 중요해 보여도 넣지 않습니다(근거 없는 서술 금지 — 정확성 최우선). "
        "특정 매체의 분석·발언을 요약에 넣으려면 그 매체의 해당 기사가 [기사 목록]에 있어 id로 연결될 때만 서술하세요.\n"
        "중요 규칙:\n"
        "- [카타르현지]는 '카타르 매체발'이라는 출처 표시일 뿐, 그 자체로 사안 가치를 부여하지 않습니다. "
        "카타르가 실제로 역할·조치를 한 사안(중재·성명·정상외교·지원·군사·에너지 계약 등)이나, 카타르가 공격·공습을 당하거나 "
        "카타르 국익·안보·영공·경제·에너지·교민 안전에 직접 영향을 주는 사안만 '카타르 관련'으로 최우선하세요. 그런 카타르 실질 관여 사안이 있으면 반드시 1개 이상 만들고 관련 [카타르현지] 기사를 ids에 우선 포함하세요. "
        "단, 카타르 매체에 실렸을 뿐 카타르의 역할이 없고 정세·에너지·경제 함의도 없는 연성기사(예: 난민 개인사 미담, 지역 생활기사)는 "
        "최우선은커녕 사안으로 만들지 마세요.\n"
        "- 각 사안의 ids에는 그 사안과 관련된 카타르·이란·해외·국내 4개 권역의 '주요(메이저) 기사를 가능한 한 빠짐없이' 넣으세요"
        "(권역별 최대 4~5개까지). 요약 옆에서 웬만한 주요 기사가 다 보이게 하는 것이 목표입니다.\n"
        "- 동일 내용이면 **원(原)보도처·1차 매체를 우선**하세요. 우선순위: ①사건 당사국·현지매체(QNA/Al Jazeera/Gulf Times/Peninsula/Doha News, 이란 Press TV/Tasnim/Mehr/IRNA, 이스라엘 Times of Israel/Jerusalem Post) "
        "②국제 통신·속보 매체(Reuters/AP/AFP/Bloomberg/CNN/BBC/Guardian/NYT/WSJ/Al Arabiya/Anadolu/Middle East Eye) ③한국 매체(연합/뉴시스/KBS/MBC/SBS/조선/중앙/동아/한겨레/경향/한국경제/매일경제 — 대개 전재·2차이므로 보완용). "
        "국제 현안에서 ①②의 1차 기사가 목록에 있으면 반드시 그 id를 우선 포함하고, 한국 기사만으로 사안 링크를 채우지 마세요.\n"
        "- 제공된 기사에 없는 사실·수치는 절대 창작 금지. 한국어로. 반드시 아래 JSON만 출력:\n"
        "{\"issues\":[{\"theme\":\"\",\"summary\":[\"\",\"\"],\"qatar_impact\":[],\"qatar_impact_ids\":[],\"ids\":[0,1]}]}\n\n"
        f"[커버기간] {win_label}\n[기사 목록]\n" + "\n".join(lines)
    )
    # 이슈 생성은 품질 핵심이므로, 빈 결과/파싱 실패 시 flat 폴백 대신 최대 4회 재시도(백오프로 간헐적 한도초과 회복)
    for attempt in range(4):
        out = gemini_generate(prompt, json_mode=True)
        if out:
            try:
                data = json.loads(out)
                issues = data.get("issues") if isinstance(data, dict) else None
                if issues and isinstance(issues, list):
                    # LLM이 문자열/비정상 원소를 섞어 반환해도 빌드가 죽지 않도록 dict 원소만 채택
                    issues = [x for x in issues if isinstance(x, dict) and (x.get("theme") or x.get("summary"))]
                    if issues:
                        return issues
                _diag(f"[warn] issues parsed but empty, retry {attempt+1}/4")
            except Exception as ex:
                _diag(f"[warn] issues json parse failed: {ex}, retry {attempt+1}/4")
        else:
            _diag(f"[warn] issues empty response, retry {attempt+1}/4")
        if attempt < 3:
            time.sleep(6 * (attempt + 1))     # 6·12·18s 백오프 — 간헐적 429/한도초과 회복 대기
    return None


ISSUE_MIN_POOL = 8   # 이만큼 기사가 있으면 이슈가 나오는 게 정상 — 빈 결과면 생성 실패로 보고 재생성

def _issues_with_selfcheck(pool, win_label, weekly=False):
    """자가검증: 기사 풀이 충분한데 gemini_issues가 빈 결과를 주면(간헐적 LLM 실패로 flat 폴백되는 상황)
    백오프 후 재생성. 풀이 원래 작으면(정상적으로 이슈 없음) 그대로 둔다. 최종 실패 시에만 None(→flat).
    → '이슈가 안 나뉘고 링크도 없는' 열화 발행을 구조적으로 예방."""
    issues = gemini_issues(pool, win_label, weekly=weekly)
    if issues or len(pool) < ISSUE_MIN_POOL:
        return issues
    for delay in (20, 45):
        print(f"[selfcheck] issues empty despite {len(pool)}-article pool → retry after {delay}s")
        time.sleep(delay)
        issues = gemini_issues(pool, win_label, weekly=weekly)
        if issues:
            print(f"[selfcheck] issues recovered on retry ({len(issues)} issues)")
            return issues
    print(f"[ALARM] issues generation failed after self-check retries (pool={len(pool)}) → flat fallback")
    return None


def gemini_flat(pool, win_label):
    if not pool:
        return None
    lines = []
    for x in pool[:45]:
        tag = "[카타르] " if x["qatar"] else ""
        d = x["dt"].astimezone(TZ).strftime("%m/%d %H:%M")
        lines.append(f"- {tag}({x['source']}, {d}) {x['title']} :: {x['desc']}")
    prompt = (
        "당신은 주카타르대사관 상황실의 뉴스 요약 담당입니다. 아래 커버기간 "
        f"'{win_label}' 기사(제목/매체/발췌)를 근거로 한국어 핵심 요약을 작성하세요. 형식:\n"
        "■ 핵심 요약: (불릿 3~6개)\n■ 핵심 수치: (사상자·미사일·유가·호르무즈 비중 등 불릿; 없으면 '특이 수치 없음')\n"
        "■ 카타르 관련: (불릿 2~4개, 없으면 '해당 기간 카타르 직접 특이사항 없음')\n■ 중동 정세 주요: (불릿 3~6개)\n"
        "모든 불릿은 정부보고서식 '개조식·했음체'로, 명사형 종결어미 '-함/-음/-됨/-임/-없음'으로 끝낼 것(서술체 '-했다/-이다' 금지). "
        + _SELFCONTAINED_RULE +
        "제목·발췌에 없는 사실은 창작 금지. '- '로 시작. 마크다운 헤더(#) 금지. "
        "'(현지시간)'·'(한국시간)' 등 시간대 표기를 불릿 맨 앞에 단독으로 붙이지 말 것(필요하면 해당 시각 뒤 괄호로 녹일 것).\n"
        "【매체명 — 내용 우선】 불릿에는 **기본적으로 매체명을 넣지 말고 사실·수치만** 쓰세요. 여러 매체가 동일 보도한 사실은 매체명 나열 금지"
        "(예: '(이스라엘타임스·KBS·경향 등)' 금지). 단독·독점 보도, 공식 성명(발표 주체 명시), 상반·미확인 주장, 신뢰도가 결정적인 경우에만 출처를 밝히되 **원(原)·현지·1차 매체**를 쓰고 한국 전재 매체는 쓰지 마세요.\n\n"
        + "\n".join(lines)
    )
    return gemini_generate(prompt, json_mode=False)


def translate_issues(issues, lang):
    """사안 요약(theme/summary/figures)을 영어/아랍어로 번역. 실패 시 원문(한국어) 유지."""
    if not issues or lang == "ko":
        return issues
    target = {"en": "English", "ar": "Arabic (Modern Standard Arabic)"}.get(lang)
    if not target:
        return issues
    payload = [{"theme": i.get("theme", ""), "summary": i.get("summary", ""), "qatar_impact": i.get("qatar_impact", "")} for i in issues if isinstance(i, dict)]
    prompt = (
        f"Translate the 'theme', 'summary' and 'qatar_impact' fields of the following JSON into {target}. "
        "'summary' is an array of bullet strings — translate each element and return it as an array of the SAME length and order. "
        "'qatar_impact' may be a string or an array — translate it keeping the same type; if it is empty, return it empty. "
        "Keep all numbers, dates, currencies and proper nouns; keep any leading emoji in 'theme'. "
        "Return ONLY a JSON object of the exact form {\"issues\":[{\"theme\":\"\",\"summary\":[\"\"],\"qatar_impact\":\"\"}]} "
        "with the same number and order of items, no commentary.\n\n"
        + json.dumps({"issues": payload}, ensure_ascii=False))
    out = gemini_generate(prompt, json_mode=True)
    if not out:
        return issues
    try:
        tr = json.loads(out).get("issues")
        if isinstance(tr, list) and len(tr) == len(issues):
            merged = []
            for orig, t in zip(issues, tr):
                m = dict(orig)
                if isinstance(t, dict):
                    m["theme"] = t.get("theme") or orig.get("theme", "")
                    if t.get("summary"):
                        m["summary"] = t.get("summary")
                    if t.get("qatar_impact"):
                        m["qatar_impact"] = t.get("qatar_impact")
                merged.append(m)
            return merged
    except Exception as ex:
        print(f"[warn] translate_issues {lang} failed: {ex}")
    return issues


_GOV_ACTOR_KW = ["prime minister", "pm ", " pm", "emir", "amir", "foreign minister",
                 "minister of foreign", "interior minister", "minister of interior",
                 "defense minister", "minister of defense", "cabinet", "mofa",
                 "qatarenergy", "qatar energy", "gco"]
_GOV_ACTOR_KO = ["총리", "외교장관", "외교부", "내무장관", "내무부", "에미르", "국왕",
                 "국방장관", "국방부", "각료", "장관"]
_GOV_WAR_KW = ["iran", "war", "strike", "ceasefire", "truce", "de-escalat", "deescalat",
               "tension", "dialogue", "diplomacy", "mediat", "nuclear", "hormuz",
               "escalat", "gulf security"]
_GOV_WAR_KO = ["이란", "전쟁", "긴장", "중재", "정전", "휴전", "공습", "핵", "호르무즈",
               "확전", "외교", "대화"]

# 요약 불릿 자기완결성 규칙(모든 요약 프롬프트 공통) — 앞 맥락을 전제하는 지시어로 시작 금지.
_SELFCONTAINED_RULE = (
    "【자기완결성】 각 불릿은 그 자체만 읽어도 무슨 사안인지 이해되게 쓰세요. "
    "'이번 로드맵은/이 협정은/해당 계획은/동 사안은/이는/그것은' 처럼 앞 맥락(독자가 이미 안다고 전제하는 지시어)"
    "으로 시작하지 말고, **주체·대상·핵심 사건을 불릿 안에 명시**하세요"
    "(예: '이번 로드맵은 카타르가 아프리카 분쟁 중재를 확대하는 사례임'(X) → "
    "'카타르가 ○○ 로드맵에 서명하며 아프리카 분쟁 중재 역할을 확대함'(O)). "
)

# 중동 밖(역외) 사안 판별 — 정부동향 결과에도 결정론적으로 적용(프롬프트만으론 새는 아프리카·역외 중재 차단).
_GOV_OFFREGION_KW = ("콩고", "수단", "아프리카", "중남미", "아프가니스탄", "우크라이나", "베네수엘라", "벨라루스")
_GOV_MIDEAST_KW = ("이란", "이스라엘", "가자", "호르무즈", "걸프", "레바논", "예멘", "홍해",
                   "사우디", "이집트", "시리아", "요르단", "쿠웨이트", "바레인", "uae", "튀르키예", "미국")


def _gov_is_offregion(s):
    """불릿 내용이 중동 밖(아프리카·역외) 사안인지 — 역외 지명이 있고 중동 정세 지명이 전혀 없으면 True(정부동향 제외).
    ('카타르'는 모든 불릿에 있으므로 중동 판정에서 제외)."""
    sl = (s or "").lower()
    if not any(o in sl for o in _GOV_OFFREGION_KW):
        return False
    return not any(m in sl for m in _GOV_MIDEAST_KW)

def _gov_ai_from_hits(hits):
    """키워드로 걸러낸 '카타르 정부+정세' 기사들만 따로 AI에 넘겨, 구체적 동향 불릿을 뽑는 2차 요약.
    1차 strict 추출이 빈 배열을 준 회차에도 '무슨 동향인지'를 실제 내용으로 채우기 위함(안내문 방지).
    반환: [{"t": 한국어 불릿, "links": [(매체, url), ...]}] (실패·무내용 시 [])."""
    if not hits:
        return []
    lines = []
    for i, x in enumerate(hits[:24]):
        d = x["dt"].astimezone(TZ).strftime("%m/%d %H:%M")
        desc = (x.get("desc") or "")[:DESC_MAX]
        lines.append(f"{i}: ({x.get('source', '')}, {d}) {x.get('title', '')} :: {desc}")
    prompt = (
        "당신은 주카타르대사관 상황실 분석관입니다. 아래 [기사 목록]은 '카타르 정부·지도부'와 "
        "중동 정세(전쟁·역내 안보)가 함께 걸린 기사만 추린 것입니다. "
        "각 사안을 한국어 정부보고서식 개조식(명사형 종결 '-함/-음/-됨/-임')으로, **무슨 동향인지 구체적으로** "
        "(누가·무엇을·언제·핵심 내용·수치·배경·함의) 1~2문장으로 정리하세요. "
        "'상세는 링크/하단 목록 참조' 같은 **안내문은 절대 금지** — 동향 내용 자체를 서술하세요. "
        "'긴장 상황을 논의함'처럼 뭉뚱그리지 말고 기사에 보도된 구체적 논의·촉구·합의 내용(무엇을 다뤘는지)을 담으세요. "
        "'중동'으로 표기(원문 'West Asia/서아시아'도 '중동'으로), '서아시아(중동)' 병기 금지. 중동+글로벌 안정을 함께 다뤘으면 실제 범위를 그대로 반영. "
        + _SELFCONTAINED_RULE +
        "카타르 정부·지도부가 주체인 행보(중재·촉구·규탄·통화·회담·성명·조치)를 우선하되, "
        "카타르가 대상·당사자로 연루된 정세 동향도 사실대로 담으세요. "
        "【제외】카타르 정부·지도부가 주체도 당사자도 아닌 기사(예: 쿠웨이트·UAE·사우디 등 타국 정부만의 동향을 "
        "카타르 국영통신(QNA) 등 카타르 매체가 단순 보도한 것)는 카타르 정부 동향이 아니므로 **반드시 제외**하세요. "
        "이런 기사만 있고 카타르 정부·지도부 관련 동향이 전혀 없으면 주저 없이 {\"gov\":[]}를 반환하세요. "
        "같은 사안은 하나로 묶고 최대 4개. 반드시 [기사 목록]에 근거가 있는 것만 쓰고 원문에 없는 내용 창작 금지. "
        "각 항목에 근거 기사 번호(id) 1~3개를 담으세요. "
        "출력은 오직 JSON: {\"gov\":[{\"t\":\"불릿\",\"ids\":[0]}]} (쓸 내용이 전혀 없으면 {\"gov\":[]}).\n\n"
        "[기사 목록]\n" + "\n".join(lines))
    out = gemini_generate(prompt, json_mode=True)
    if not out:
        return []
    try:
        g = json.loads(out).get("gov")
        if not isinstance(g, list):
            return []
        res = []
        for item in g[:4]:
            if not isinstance(item, dict):
                continue
            t = _clean_bullet(item.get("t") or "")
            if not t or _gov_is_offregion(t):             # 중동 밖(아프리카·역외) 사안 제외
                continue
            links, seen = [], set()
            for i in (item.get("ids") or [])[:8]:
                if isinstance(i, int) and 0 <= i < len(hits):
                    key = hits[i].get("link")
                    if key and key not in seen:
                        seen.add(key)
                        links.append((hits[i].get("source", ""), key))
                if len(links) >= 5:
                    break
            res.append({"t": t, "links": links})
        return res
    except Exception as ex:
        print(f"[warn] gov ai-from-hits parse failed: {ex}")
        return []


def _gov_kw_fallback(qpool):
    """1차 정부동향 AI 추출이 빈 배열을 준 회차라도, 카타르 정부 인사(총리·장관·에미르 등)+전쟁/긴장
    키워드가 뚜렷한 기사가 있으면, 그 기사들만 따로 2차 AI 요약해 '동향 내용 자체'를 채우는 안전장치.
    2차 AI마저 (근거 부족·카타르 정부 무관으로) 빈 배열을 주면 억지로 채우지 않고 빈 값을 반환한다
    → 섹션은 '특이사항 없음'으로 정직하게 표시.
    (원문 헤드라인 나열은 폐기 — 키워드 오탐 기사·영어 원문이 카타르 정부 동향인 양 노출되던 문제 차단.
     과거의 '…확인 요망(자동 감지)' 식 안내문도 폐기.)"""
    hits, seen = [], set()
    for x in qpool:
        t = x.get("title") or ""
        low = t.lower()
        actor = any(k in low for k in _GOV_ACTOR_KW) or any(k in t for k in _GOV_ACTOR_KO)
        war = any(k in low for k in _GOV_WAR_KW) or any(k in t for k in _GOV_WAR_KO)
        k = x.get("link")
        if actor and war and k and k not in seen:
            seen.add(k)
            hits.append(x)
    if not hits:
        return []
    # 검출 기사만 넘겨 구체적 동향을 2차 AI 요약. 근거가 없으면 []( = '특이사항 없음')로 정직하게 둔다.
    return _gov_ai_from_hits(hits)


def _qatar_gov_pool(items):
    """정부 동향 추출 전용 풀 — 카타르 관련 기사 전량(메이저 매체 우선 정렬).
    이슈풀(build_issue_pool)의 카타르 22개 상한이나 offtopic 주제필터를 거치지 않은 원본을 넘겨
    정부 동향이 상한·오제거로 누락되지 않게 한다. gemini_qatar_gov가 내부에서 앞 80개까지 사용.
    단, 보고서(연구기관 분석)는 '정부 행위'가 아니므로 정부 동향 풀에서 제외한다."""
    qat = [x for x in items if (x.get("qatar") or x.get("region") == "qatar") and not x.get("report")]
    return [x for x in qat if _is_major(x)] + [x for x in qat if not _is_major(x)]


def gemini_qatar_gov(pool, win_label):
    """카타르 '정부' 공식 동향만 별도 경량 추출(코어 이슈 로직과 분리). 카타르 관련 기사만 대상.
    반환: [{"t": 한국어 불릿, "links": [(매체, url), ...]}] 리스트(없으면 [])."""
    qpool = [x for x in pool if x.get("qatar") or x.get("region") == "qatar"]
    if not qpool:
        return []
    lines = []
    for i, x in enumerate(qpool[:80]):
        d = x["dt"].astimezone(TZ).strftime("%m/%d %H:%M")
        desc = (x.get("desc") or "")[:DESC_MAX]
        lines.append(f"{i}: ({x['source']}, {d}) {x['title']} :: {desc}")
    prompt = (
        "당신은 주카타르대사관 상황실 분석관입니다. 아래 [기사 목록]에서 **중동 정세(미·이스라엘-이란 전쟁·역내 안보)와 관련된 '카타르 정부·지도부'의 동향**을 뽑아 한국어로 정리하세요. "
        "대상: 카타르 국왕(에미르)·총리·부총리·외교부(MOFA)·국방부·내무부·정부커뮤니케이션실(GCO)·카타르에너지(QatarEnergy)·QNA 등 카타르 정부·국영기관, 그리고 '카타르(도하)'가 주체가 되는 중재·외교·회담·협의·성명·조치·촉구. "
        "【중요 — 공식 발표가 아니어도 포함】 꼭 카타르 정부의 '공식 성명·발표'로 국한하지 마세요. **기사 본문에 카타르 정부·지도부의 전쟁·정세 관련 활동·행보·입장·중재 노력이 언급되면, 그 기사를 보도한 매체가 카타르 국영이 아니어도(로이터·AP·알자지라·외신 등 제3자 보도라도) 반드시 포함**하세요. 핵심은 '보도 주체'가 아니라 '내용이 카타르 정부의 정세 관련 행보인가'입니다. "
        "**카타르가 참여·서명한 GCC(걸프협력회의)·아랍연맹 공동성명이나 정상·외교장관 회의 결과도 포함**하세요(정세 관련일 때). "
        "【반드시 포함해야 하는 예시】 (1) 카타르가 미·이란 합의(MOU) 이행을 위해 걸프국들의 공동 조율·중재를 촉구하거나 조율하는 행보, (2) 총리·외교장관이 당사국·역내국(이집트·쿠웨이트·사우디·요르단 등)에 대화·긴장완화·확전 저지를 촉구/협의하는 발언·통화·회담, (3) 내무장관 등 각료가 이란 측 카운터파트와 갖는 통화, (4) 에미르·GCO·MOFA의 정세 관련 성명, (5) **카타르의 가자 정전·인질·구호 중재 외교**(하마스-이스라엘 중재국으로서 이스라엘에 대한 압박 촉구·정전 준수 재확인·합의 진전 시사 등)도 반드시 포함 — 이런 카타르 주체의 정세 관련 행보는 '의례적 외교'가 아니라 **핵심 정부 동향이므로 반드시 포함**하세요. "
        "【이슈와의 정합성】 아래에서 만들 '이슈별 요약'에 카타르 정부·지도부의 행보(중재·촉구·규탄·통화·성명 등)가 등장하면, 그 사안은 **반드시 이 정부 동향 섹션에도 포함**하세요(이슈에는 있는데 정부 동향에서 빠지는 일이 없어야 함). "
        "【엄격】 반드시 [기사 목록]에 근거가 있는 것만. 원문에 없는 내용·추정 창작 절대 금지. "
        "**【기사에 명시된 카타르 정부 행위만 — 추론·해석 금지(매우 중요)】 각 불릿은 기사에 '명시적으로 보도된 카타르 정부·지도부의 구체적 행위(성명 발표·통화·회담·중재·서명·규탄·촉구·환영 등, 누가·무엇을·언제)'만 담으세요. "
        "기사 주제가 타국·타 주체의 행위(예: 이스라엘의 거부·미국의 발표·이란의 조치)이고 카타르는 배경·맥락으로만 언급될 뿐 그 기사에 카타르 정부의 구체적 행위가 없으면 **불릿으로 만들지 마세요**(카타르의 관여·역할을 추론해 만들어내지 말 것). "
        "**카타르의 역할·입지에 대한 일반적 서술('중재국 역할을 지속해옴'), 향후 영향·전망 추측('~에 영향을 줄 수 있는 사안임', '~할 가능성', '~로 해석됨'), 배경 해설은 정부 '동향'이 아니므로 금지** — 오직 이번 기간에 실제로 일어난, 기사에 적힌 카타르 정부의 행위만.** "
        "제외 대상: **카타르 정부·지도부가 주체·당사자가 아닌, 순전히 타국만의 동향(카타르와 무관)**, 중동 정세·전쟁과 무관한 카타르 정부 활동(타 대륙 산불·재난 구조대 파견, 환경·스포츠·문화·조세·일반 행정 등), 단순 축전·조전 — 이 섹션은 오직 '중동 정세(전쟁·역내 안보)' 관련 카타르 정부 동향만 담습니다. "
        "**【과거 사건 재탕·회고 기사 제외(중요)】 이 섹션은 '이번 모니터링 기간에 새로 일어난' 카타르 정부의 행위만 담습니다. 기사의 게시 시각이 최신이어도, 그 내용이 **수개월 전 발생한 과거 사건**(예: 개전 초기의 에너지 시설 피해·불가항력 선언, 그때 발표된 생산능력 손실 전망 등)을 뒤늦게 재보도·요약·회고하거나 그 여파를 해설하는 것이면 '새 동향'이 아니므로 **제외**하세요. '이번 기간에 카타르 정부가 무엇을 했는가'가 아니라 '과거에 무슨 일이 있었는가'를 설명하는 기사는 넣지 마세요. "
        "**【에너지 시황·경영 코멘트 제외】 카타르에너지(QatarEnergy) 관련은 '전쟁·정세에 따른 공식 조치·성명'(예: 불가항력 선언, 공급 중단·재개 발표, 정세 관련 공식 입장)만 포함하세요. 단순 생산량·수출량·가격 전망, 투자·증산 계획, 시장 영향 분석 같은 **에너지 시황·기업 경영성 코멘트는 '정세 관련 정부 동향'이 아니므로 제외**하세요. "
        "**【중동 밖 중재는 제외(중요)】 카타르가 주도·중재해도 그 대상이 중동·역내(카타르·이란·이스라엘·미국-이란 전쟁·걸프·레바논·홍해·호르무즈·가자·예멘) 밖이면 이 섹션에서 제외하세요 — 예: DR콩고·수단·아프리카·중남미·아프가니스탄 등 역외 분쟁 중재·평화프로세스·수감자 석방은 카타르의 성과여도 '중동 정세'가 아니므로 넣지 마세요.** "
        "**【능동적 공동행동은 포함, 곁다리 언급은 제외】 카타르 정부가 중동 정세 사안에서 여러 국가와 함께 능동적으로 취한 공동행동(공동성명 서명·공동 규탄·공동 중재·정상/외교장관 공동회의 등)은 카타르의 행위이므로 반드시 포함하세요(예: '카타르 등 8개국이 이스라엘의 가자 위반을 규탄하는 공동성명 발표'는 포함). 다만 카타르가 능동적 주체가 아니라 타국 주도 사건에 곁다리로 언급되거나(예: 타국 간 협정을 '…등 다수국이 환영', 카타르 전(前)직 인사의 개인 논평), 카타르의 실제 행위 없이 이름만 나열된 경우는 별도 불릿으로 만들지 마세요.** "
        "**【기구 수장 개인 성명 제외(중요)】 아랍연맹(사무총장 아불 게이트 등)·GCC·OIC·유엔 등 국제·역내 기구 '수장(사무총장·대변인 등) 개인의 성명·규탄·발언'은, 카타르가 그 기구의 회원국이라는 이유만으로 '카타르 정부 동향'이 되지 않습니다 — 카타르 정부·지도부의 구체적 행위가 그 기사에 함께 명시되지 않는 한 별도 불릿으로 만들지 마세요('아랍연맹이 …규탄'처럼 카타르를 괄호로 끼워 넣어 카타르 동향인 것처럼 서술 금지). 회원국들이 함께 채택·서명한 '공동성명·정상회의 결의'에 카타르가 실제 참여한 경우만 포함 대상입니다.** "
        "각 항목은 정부보고서식 개조식·명사형 종결('-함/-음/-됨/-임')로 쓰되, 내용이 있으면 **1~2문장으로 자세히**(누가·무엇을·언제·핵심 내용·수치·배경·함의) 담고 최대 4개. "
        "**【빈약한 요약 금지 — 실제 내용을 담을 것】 '긴장 상황을 논의함/협의함'처럼 알맹이 없이 뭉뚱그리지 말고, 기사에 보도된 **구체적 논의·촉구·합의 내용**(예: 가자 정전·인질, 호르무즈 통항·해상안전, 에너지·글로벌 시장 안정, 확전 저지, 특정국에 대한 촉구 등 실제로 무엇을 다뤘는지)을 담아 요약만으로 사안이 이해되게 쓰세요. 통화·회담이면 '무슨 주제로, 어떤 핵심 메시지·입장을, 어떤 맥락에서' 나눴는지를 기사 근거로 충실히 서술하세요(추정·창작 없이, 기사에 있는 구체 내용을 최대한 반영).** "
        "**【용어·범위】 한국어 독자 기준으로 '중동'으로 표기하세요 — 원문이 'West Asia/서아시아'로 써도 '중동'으로 옮기고 '서아시아(중동)' 같은 병기는 쓰지 마세요. 또 논의가 중동에 국한되지 않고 역내·글로벌 안정을 함께 다뤘으면 '중동 및 글로벌 안정'처럼 실제 범위를 그대로 반영하고, 넓은 대화를 '중동 긴장'으로 좁히지 마세요.** "
        + _SELFCONTAINED_RULE +
        "**【카타르를 주어로 앞세울 것】 각 항목은 카타르 정부·지도부(에미르·총리·외교장관·각료·MOFA·GCO·QatarEnergy 등)의 행위를 문장 맨 앞 주어로 서술하세요 — 타국·국제기구(사우디·튀르키예·유엔 안보리 등)나 사건 배경이 앞서고 카타르의 행위가 문장 끝에 곁다리로 묻히면 안 됩니다(그런 경우 카타르 행위를 주어로 문장을 다시 구성).** "
        "**아래 이슈별 언론동향과 내용이 겹쳐도 무방합니다 — 카타르 정부의 정세 관련 행보이면 반드시 포함**하세요(정부 동향은 별도로 중요). "
        "각 항목에는 그 동향을 보도한 기사 id를 **카타르 현지·1차 매체를 우선해 빠짐없이(최대 5개)** 담으세요. "
        "**【ids는 그 카타르 행위를 '직접' 보도한 기사만, 단 빠짐없이】 ids에는 그 불릿의 카타르 정부 행위를 직접 다룬 기사만 넣으세요 — 같은 국면의 배경·다른 측면 기사(예: 그 사건을 촉발한 타국 협정·공격 기사)나, 관련은 있으나 그 카타르 행위 자체를 보도하지 않은 기사는 절대 넣지 마세요(무관한 링크가 붙는 원인). "
        "**단, 같은 카타르 정부 동향을 여러 매체가 보도했으면(카타르 현지·아랍·국제) 그 기사 id들을 카타르 현지·1차 매체를 우선해 '모두' 넣으세요 — 직접 보도한 관련 기사를 하나만 남기고 빠뜨리지 말 것(독자가 여러 출처를 비교할 수 있게).** 정말 한 매체만 보도했을 때만 id 1개입니다.** "
        "**【영문 링크 반드시 병기(중요)】 같은 카타르 정부 동향을 아랍어 기사(QNA 아랍어·العرب 등)와 영문 기사(QNA English·Gulf Times·The Peninsula·Qatar Tribune·Al Jazeera·Reuters·AP·Anadolu 등)가 함께 보도했으면, 아랍어 id만 넣지 말고 그 영문 기사 id도 반드시 함께 넣으세요 — 이 페이지는 영문·아랍어 판으로도 제공되므로 아랍어를 못 읽는 독자가 원문을 확인할 영문 출처가 최소 1개는 있어야 합니다. 영문판이 [기사 목록]에 있으면 절대 빠뜨리지 마세요.** "
        "카타르 정부·지도부가 주체인 정세 관련 동향이 [기사 목록]에 전혀 없을 때만 빈 배열을 반환하세요. "
        "출력은 오직 JSON: {\"gov\":[{\"t\":\"불릿\",\"ids\":[0]}]} (없으면 {\"gov\":[]}).\n\n"
        f"[커버기간] {win_label}\n[기사 목록]\n" + "\n".join(lines))
    out = gemini_generate(prompt, json_mode=True)
    if not out:
        return _gov_kw_fallback(qpool)
    try:
        g = json.loads(out).get("gov")
        if not isinstance(g, list):
            return _gov_kw_fallback(qpool)
        res = []
        for item in g[:4]:                                # 프롬프트 '최대 4개'와 일치
            if not isinstance(item, dict):
                continue
            t = _clean_bullet(item.get("t") or "")        # '(기사 N)'·문두 날짜 등 찌꺼기 정제
            if not t or _gov_is_offregion(t):             # 중동 밖(아프리카·역외) 사안은 정부동향에서 제외
                continue
            links, seen = [], set()
            for i in (item.get("ids") or [])[:8]:
                if isinstance(i, int) and 0 <= i < len(qpool):
                    x = qpool[i]
                    key = x.get("link")
                    if key and key not in seen:
                        seen.add(key)
                        links.append((x.get("source", ""), key))
                if len(links) >= 5:
                    break
            res.append({"t": t, "links": links})
        return res or _gov_kw_fallback(qpool)
    except Exception as ex:
        print(f"[warn] qatar_gov parse failed: {ex}")
    return _gov_kw_fallback(qpool)


# 이슈에 카타르 정부 관련 내용이 있으면 '정부 동향'에도 반드시 잡히도록 하는 결정론적 보완(누락 방지)
_GOV_QA_ACTOR = ["카타르", "도하", "에미르", "국왕", "총리", "부총리", "외교장관", "외무장관",
                 "내무장관", "국방장관", "카타르에너지", "gco", "mofa", "qna", "카타르통신"]
_GOV_QA_ACTION = ["중재", "촉구", "규탄", "통화", "회담", "협의", "성명", "조율", "환영", "발표",
                  "항의", "요청", "지지", "재확인", "밝힘", "논의", "제안", "시사", "경고", "비판", "합의"]


def _gov_safety_net(issues, gov, pool):
    """이슈 요약에 '카타르 정부·지도부'의 행보(중재·촉구·규탄·통화·성명 등)가 있으면,
    AI 정부동향 추출이 놓쳤더라도 그 문장을 정부동향에 반드시 반영. 이미 담긴 내용은 건너뜀."""
    if not issues:
        return gov or []
    gov = list(gov or [])

    def _norm(s):
        return re.sub(r"\s+", "", (s or "")).lower()

    gov_norm = _norm(" ".join(g.get("t", "") for g in gov))
    for iss in issues:
        if not isinstance(iss, dict):
            continue
        cand = None
        for s in (list(iss.get("summary") or []) + [iss.get("theme", "")]):
            if not (("카타르" in s or "도하" in s) and any(a in s.lower() for a in _GOV_QA_ACTOR)
                    and any(v in s for v in _GOV_QA_ACTION)):
                continue
            # (a) 중동 밖 사안(아프리카·역외 분쟁 등)은 정부 동향에서 제외 — 중동 정세 관련만.
            if any(o in s for o in ("콩고", "아프리카", "수단", "중남미", "아프가니스탄")) \
                    and not any(m in s for m in ("이란", "이스라엘", "가자", "호르무즈", "걸프",
                                                 "레바논", "예멘", "홍해", "사우디", "이집트")):
                continue
            # (b) 카타르 행위가 문장 꼬리에만 등장하는 희석형(타국·배경이 앞서고 카타르가 뒤로 밀린 문장)은 제외.
            qpos = min([s.find(k) for k in ("카타르", "도하") if k in s] or [0])
            if qpos > len(s) * 0.6:
                continue
            cand = s
            break
        if not cand:
            continue
        b = _clean_bullet(cand)
        if not b or _norm(b)[:18] in gov_norm:      # 이미 정부동향에 있으면 skip
            continue
        links, seen = [], set()
        for j in (iss.get("ids") or [])[:8]:
            if isinstance(j, int) and 0 <= j < len(pool):
                u = pool[j].get("link")
                src = pool[j].get("source", "")
                qatari = any(k in (src or "").lower() for k in
                             ["qatar", "aljazeera", "peninsula", "gulf times", "qna", "tribune", "lusail", "doha"])
                if u and u not in seen and (qatari or not links):
                    seen.add(u)
                    links.append((src, u))
            if len(links) >= 2:
                break
        gov.append({"t": b, "links": links})
        gov_norm += _norm(b)
    return gov[:6]


def _gov_translate_batch(texts, target):
    """texts를 target 언어로 배치 번역. 성공 시 같은 길이 리스트(항목별 실패는 None),
    호출·파싱 실패·개수 불일치 시 None(→ 호출부가 항목별 재시도로 전환)."""
    prompt = (
        f"Translate each string in this JSON array into {target}, keeping numbers, dates and proper nouns. "
        "Return ONLY a JSON object {\"t\":[\"\"]} with the same number and order of items, no commentary.\n\n"
        + json.dumps({"t": texts}, ensure_ascii=False))
    for _attempt in range(2):
        out = gemini_generate(prompt, json_mode=True)
        if not out:
            continue
        try:
            tr = json.loads(_extract_json(out)).get("t")
            if isinstance(tr, list) and len(tr) == len(texts):
                return [t if isinstance(t, str) and t.strip() else None for t in tr]
        except Exception as ex:
            print(f"[warn] translate_gov batch failed (attempt {_attempt+1}/2): {ex}")
    return None


def _gov_translate_one(text, target):
    """단일 문자열 번역(개수 불일치 원천 차단). 실패 시 None."""
    prompt = (
        f"Translate the following text into {target}, keeping numbers, dates and proper nouns. "
        "Return ONLY the translated text — no commentary, labels, or surrounding quotes.\n\n" + text)
    out = gemini_generate(prompt, json_mode=False)
    if out:
        out = out.strip().strip('"').strip()
    return out or None


def translate_gov(gov, lang):
    """정부 동향 불릿(dict 리스트)의 텍스트만 영어/아랍어로 번역. 링크는 유지.
    배치 1회 실패가 전량 한국어로 폴백되던 문제를 방지 — 배치가 놓친 항목만 항목별로
    재시도하고, 그래도 실패한 항목만 원문 유지(로그로 잔존 표시)."""
    if not gov or lang == "ko":
        return gov
    target = {"en": "English", "ar": "Arabic (Modern Standard Arabic)"}.get(lang)
    if not target:
        return gov
    texts = [g["t"] for g in gov]
    res = _gov_translate_batch(texts, target)
    if res is None:
        res = [None] * len(texts)
    for i, t in enumerate(res):
        if not t:
            res[i] = _gov_translate_one(texts[i], target)
    n_fail = sum(1 for t in res if not t)
    if n_fail:
        print(f"[warn] translate_gov {lang}: {n_fail}/{len(texts)} item(s) fell back to source(ko)")
    return [{"t": (t if t else o["t"]), "links": o["links"]} for o, t in zip(gov, res)]


def render_qatar_gov(gov, lang="ko", weekly=False):
    """카타르 정부 동향 섹션 — '오늘 일일 요약'과 동일한 섹션 제목(왼쪽 바) + 이슈 박스와 같은 모양의 흰색 박스.
    항상 표시, 동향 없으면 '금일 별도 동향 무'. 각 동향에 출처 링크(↗) 포함.
    weekly=True(주간 단독 페이지)면 '지난주 카타르 정부동향' 헤더 사용."""
    L = LANG.get(lang, LANG["ko"])
    _gh = L.get("gov_head_wk", L["gov_head"]) if weekly else L["gov_head"]
    head = f'<div class="sumhead"><span class="bar"></span>{esc(_gh)}</div>'
    if gov:
        lis = []
        for g in gov:
            chips = "".join(
                f'<a class="govlink" href="{esc(u)}" target="_blank" rel="noopener">↗ {esc(s)}</a>'
                for s, u in (g.get("links") or []) if u)
            lis.append(f'<li>{esc(g["t"])}{(" " + chips) if chips else ""}</li>')
        body = '<ul class="govul">' + "".join(lis) + "</ul>"
    else:
        body = f'<div class="govnone">{esc(L["gov_none"])}</div>'
    return head + f'<div class="govcard">{body}</div>'


# ───────────────────── 렌더링 ─────────────────────
def ago(dt, now, L=None):
    L = L or LANG["ko"]
    m = int((now - dt).total_seconds() // 60)
    if m < 60: return L["ago_min"].format(n=m)
    if m < 1440: return L["ago_hr"].format(n=m // 60)
    return L["ago_day"].format(n=m // 1440)


def esc(s):
    return html.escape(s or "", quote=True)


def li(x, now_utc, L=None, lang="ko"):
    L = L or LANG["ko"]
    d = x["dt"].astimezone(TZ).strftime("%m/%d %H:%M")
    meta = " · ".join([esc(x["source"]), d, ago(x["dt"], now_utc, L)])
    title = x.get("title") or ""
    # 한국·영어 페이지: 아랍/페르시아어 원문 기사는 제목 대신 '[현지어 원문] 출처'로 표시한다.
    #   ★ 목록에서 '삭제'하지 않으므로 전체 목록 총계(=상단 모니터링 건수)는 그대로 유지된다.
    #   아랍어 본문 설명(desc)도 함께 감춰 아랍어 노출을 없앤다. 아랍어 페이지는 원문 그대로.
    if lang != "ar" and _LOCAL_SCRIPT.search(title):
        tag = {"ko": "[현지어 원문]", "en": "[original-language]"}.get(lang, "[original-language]")
        src = _src_label(x, lang)
        meta_n = " · ".join([esc(src), d, ago(x["dt"], now_utc, L)])
        return (f'<li><a href="{esc(x["link"])}" target="_blank" rel="noopener">{esc(tag)} {esc(src)}</a>'
                f'<div class="meta">({meta_n})</div></li>')
    desc = f'<div class="dsc">{esc(x["desc"])}</div>' if x["desc"] else ""
    return (f'<li><a href="{esc(x["link"])}" target="_blank" rel="noopener">{esc(title)}</a>'
            f'{desc}<div class="meta">({meta})</div></li>')


def _clean_bullet(s):
    s = str(s or "")
    s = re.sub(r"\(\s*(?:기사|article|مقال)[^)]*\)", "", s, flags=re.I)   # (기사 8·21) 류 표기 제거
    s = re.sub(r"\s*[,，]?\s*(?:기사|article)\s*\d+(?:\s*[·,]\s*\d+)*", "", s, flags=re.I)  # '…, 기사 8' 같은 내부 잔여 표기 제거
    s = re.sub(r"\(\s*\)", "", s)  # 위 제거로 빈 괄호가 남으면 정리
    s = re.sub(r"^\s*\d{1,2}\s*[/·.\-]\s*\d{1,2}\.?\s*", "", s)            # 문두 날짜(7/31 등) 제거
    return re.sub(r"\s{2,}", " ", s).strip()


def _summary_bullets(summary):
    if isinstance(summary, list):
        items = summary
    else:
        s = str(summary or "")
        items = re.split(r"\n+", s) if "\n" in s else [s]
    return [c for c in (_clean_bullet(x) for x in items) if c]


# 아랍/페르시아어(아랍문자) 감지 — 소스는 ASCII만 쓰도록 chr()로 문자범위를 구성(보이지 않는 경계문자 방지).
_LOCAL_SCRIPT = re.compile("[%s-%s%s-%s]" % (chr(0x0600), chr(0x06FF), chr(0x0750), chr(0x077F)))


def _src_label(x, lang="ko"):
    """중립 라벨에 쓸 '출처' 표기 — 출처명이 아랍문자면 홈페이지(shref) 도메인(라틴)으로 대체,
    그것도 없으면 '현지 매체'로. (중립 라벨/메타에 아랍어가 다시 새는 것을 막는다.)"""
    src = (x.get("source") or "").strip()
    if src and not _LOCAL_SCRIPT.search(src):
        return src
    m = re.search(r"https?://(?:www\.)?([^/]+)", x.get("shref") or "")
    if m and not _LOCAL_SCRIPT.search(m.group(1)):
        return m.group(1)
    return {"ko": "현지 매체", "en": "local outlet", "ar": src or "مصدر"}.get(lang, "local outlet")


def _alang(a):
    """기사의 1차 언어 추정 — korean 표시면 ko, 제목이 아랍문자면 ar(이란권은 fa), 그 외 en."""
    if a.get("korean"):
        return "ko"
    if _LOCAL_SCRIPT.search(a.get("title") or ""):
        return "fa" if a.get("region") == "iran" else "ar"   # 이란권=페르시아어, 그 외 아랍문자=아랍어
    return "en"


def _kept_local_links(issues, pool):
    """이슈 요약에서 '영어·국내에 밀리지 않고 살아남은' 현지어(ar/fa) 기사의 link 집합을 돌려준다.
    ※ 판정 기준은 render_issues()의 arts 현지어 dedup과 반드시 동일하게 유지할 것.
      (영어·한국어가 같은 사안을 커버하면 그 현지어는 제외, 현지어 단독 사안만 남긴다.)"""
    keep = set()
    for iss in (issues or []):
        if not isinstance(iss, dict):
            continue
        raw = iss.get("ids")
        ids = [j for j in (raw if isinstance(raw, list) else []) if isinstance(j, int) and 0 <= j < len(pool)]
        arts = [pool[j] for j in ids]
        if any(_alang(a) in ("en", "ko") for a in arts):
            arts = [a for a in arts if _alang(a) not in ("ar", "fa")]
        for a in arts:
            if _alang(a) in ("ar", "fa"):
                keep.add(a.get("link"))
    return keep


def link_row(x, lang="ko"):
    d = x["dt"].astimezone(TZ).strftime("%m/%d %H:%M")   # 게재 시각까지 표기(모니터링 기간 내 최신순 확인용)
    title = x.get("title") or ""
    # 한국·영어 페이지에서 아랍/페르시아어 원문 제목은 그대로 두면 읽기 어렵다 —
    #   제목 대신 '[현지어 원문] 출처'로 표기해 링크(출처 확인)는 살리되 아랍어 노출은 없앤다(아랍어 페이지는 원문 유지).
    if lang != "ar" and _LOCAL_SCRIPT.search(title):
        tag = {"ko": "[현지어 원문]", "en": "[original-language]"}.get(lang, "[original-language]")
        return (f'<a href="{esc(x["link"])}" target="_blank" rel="noopener">{esc(tag)} {esc(_src_label(x, lang))}'
                f'<span class="src">· {d}</span></a>')
    return (f'<a href="{esc(x["link"])}" target="_blank" rel="noopener">{esc(title)}'
            f'<span class="src">{esc(x["source"])} · {d}</span></a>')


def render_issues(issues, pool, now_utc, L=None, collapse_links=False, lang="ko"):
    L = L or LANG["ko"]
    out = []
    for n, iss in enumerate((i for i in issues if isinstance(i, dict)), 1):
        theme = esc(str(iss.get("theme", f"{L['issue']} {n}")))
        bullets = _summary_bullets(iss.get("summary", ""))
        body = ('<ul class="sumbul">' + "".join(f'<li>{esc(b)}</li>' for b in bullets) + '</ul>') if bullets else ""
        # 이슈의 유효 ids 먼저 계산(※ 박스 근거 링크 폴백에 사용)
        raw_ids = iss.get("ids")
        ids = [j for j in (raw_ids if isinstance(raw_ids, list) else []) if isinstance(j, int) and 0 <= j < len(pool)]
        # 카타르 직접 피격·피해가 이 사안에 포함되면 별도 이슈로 빼지 않고 이슈 내부에 ※ 박스로 상세 표기
        qi_items = _summary_bullets(iss.get("qatar_impact", ""))
        # ※ 박스 근거 출처를 ↗ 외부링크 칩으로. 모델이 qatar_impact_ids를 주면 그걸 쓰고,
        #  안 주면 요약 텍스트에 언급된 출처명 → (없으면) 제목에 '카타르/Qatar' 포함 기사로 자동 매칭(폴백).
        _qraw = iss.get("qatar_impact_ids")
        qi_ids = [j for j in (_qraw if isinstance(_qraw, list) else []) if isinstance(j, int) and 0 <= j < len(pool)]
        if qi_items and not qi_ids:
            _qtxt = " ".join(str(x) for x in (iss.get("qatar_impact") if isinstance(iss.get("qatar_impact"), list) else [iss.get("qatar_impact") or ""])).lower()
            for j in ids:
                _k = (pool[j].get("source") or "").split()
                if _k and _k[0].lower() in _qtxt:
                    qi_ids.append(j)
            if not qi_ids:
                _cand = [j for j in ids if ("qatar" in (pool[j].get("title") or "").lower() or "카타르" in (pool[j].get("title") or ""))]
                _cand.sort(key=lambda j: 0 if pool[j]["region"] != "korea" else 1)
                qi_ids = _cand[:2]
            qi_ids = qi_ids[:4]
        _seen_q = set()
        qi_links = ""
        for j in qi_ids:
            if j in _seen_q:
                continue
            _seen_q.add(j)
            a = pool[j]
            qi_links += (f'<a class="qlink" href="{esc(a["link"])}" target="_blank" rel="noopener" '
                         f'title="{esc(a["title"])}"><span class="ic">↗</span>{esc(a["source"])}</a>')
        qbox = (f'<div class="qimpact"><div class="qh">※ {esc(L["qbox"])}</div>'
                + '<ul class="qbul">' + "".join(f'<li>{esc(b)}</li>' for b in qi_items) + '</ul>'
                + (f'<div class="qlinks">{qi_links}</div>' if qi_links else "")
                + '</div>') if qi_items else ""
        arts = [pool[j] for j in ids]
        # 권역 그룹 내 정렬: 현재 언어판과 같은 언어의 원문을 위로(각 판이 자기 언어 1차 소스를 먼저 보게), 그 안에서 최신순.
        # 언어 판정은 모듈 레벨 _alang() 공유 — 전체 기사 목록 dedup(_kept_local_links)과 동일 기준.
        _pref = lang if lang in ("ko", "en", "ar") else "en"
        def _recent(lst):
            by_date = sorted(lst, key=lambda a: a["dt"], reverse=True)          # 먼저 최신순
            return sorted(by_date, key=lambda a: 0 if _alang(a) == _pref else 1)  # 안정정렬: 동일언어 우선(그 안 최신순 유지)
        # 현지어(아랍어·페르시아어) 링크는 '영어 미커버 누락 방지' 안전장치 — 같은 이슈를 영어·국제(또는 국내)매체가 이미 커버하면 중복이므로 제외하고,
        # 영어권이 다루지 않은 이슈일 때만 현지어 원문을 남겨 크로스체크·누락 방지. 우선순위=영어.
        if any(_alang(a) in ("en", "ko") for a in arts):
            arts = [a for a in arts if _alang(a) not in ("ar", "fa")]
        q = _recent([a for a in arts if a["region"] == "qatar"])
        ir = _recent([a for a in arts if a["region"] == "iran"])
        ov = _recent([a for a in arts if a["region"] == "overseas"])
        kr = _recent([a for a in arts if a["region"] == "korea"])
        groups = ""
        if q:  groups += f'<div class="grp"><div class="gh">{esc(L["g_qatar"])}</div>' + "".join(link_row(a, lang) for a in q) + '</div>'
        if ir: groups += f'<div class="grp"><div class="gh">{esc(L["g_iran"])}</div>' + "".join(link_row(a, lang) for a in ir) + '</div>'
        if ov: groups += f'<div class="grp"><div class="gh">{esc(L["g_over"])}</div>' + "".join(link_row(a, lang) for a in ov) + '</div>'
        if kr: groups += f'<div class="grp"><div class="gh">{esc(L["g_korea"])}</div>' + "".join(link_row(a, lang) for a in kr) + '</div>'
        if not groups:
            groups = f'<div class="grp"><div class="gh" style="color:var(--muted)">{esc(L["nomap"])}</div></div>'
        head = f'<div class="issue"><div class="ihead"><span class="num">{esc(L["issue"])} {n}</span><h2>{theme}</h2></div>'
        if collapse_links:
            # 주간: 요약을 전폭으로 보여 흐름을 직관적으로 읽게 하고, 이슈별 관련 링크는 접어두기(펼치면 표시)
            out.append(
                head
                + f'<div class="row solo"><div class="left" style="border-inline-end:none">{qbox}<div class="sh">{esc(L["key_sum"])}</div>{body}</div></div>'
                + f'<details class="linkfold"><summary>{esc(L["links_fold"])}</summary><div class="foldwrap">{groups}</div></details>'
                + '</div>')
        else:
            out.append(
                head
                + f'<div class="row"><div class="left">{qbox}<div class="sh">{esc(L["key_sum"])}</div>{body}</div>'
                + f'<div class="right">{groups}</div></div></div>')
    return "\n".join(out)


def summary_to_html(text):
    out = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        e = html.escape(line, quote=True)
        e = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", e)
        if line.lstrip().startswith("■"):
            out.append(f'<div class="sh">{e.replace("■", "").strip()}</div>')
        elif line.lstrip().startswith(("-", "•", "*")):
            out.append(f'<div class="bl">{e.lstrip("-•* ").strip()}</div>')
        else:
            out.append(f'<div class="pl">{e}</div>')
    return "\n".join(out)


def _ql_key(item):
    """관심 매체 정렬키: 한글명은 가나다 우선, 그다음 ABC(대소문자 무시)."""
    name = item[0] or ""
    first = name[0] if name else ""
    is_hangul = "가" <= first <= "힣"
    return (0 if is_hangul else 1, name.lower())


# ── 중동 전쟁 주요 일지(타임라인) — 공신력 있는 공개 출처(CFR·Wikipedia '2026 Iranian strikes on Qatar'·Stars and Stripes 등) 기반, 최신순.
# 새 사건이 생기면 이 리스트 맨 앞에 dict 하나만 추가하면 됨. q=True는 카타르 직접 관련.
# 【정비 원칙(엄수)】
#  ① 검증된 '실제 사건(팩트)'만 — 미확인·단일/2차 매체의 추정·관측·재보도성 기사는 넣지 말 것.
#  ② 중복 금지 — 기존 사건의 후속 재보도는 새 항목으로 만들지 말 것(같은 17%·불가항력 등을 날짜만 바꿔 다시 넣지 않음).
#  ③ 누락 금지 — 개전·주요 피격·정전/합의·에너지 대형 차질 등 '판세를 바꾼 중대 사건'은 빠짐없이 포함.
#  ④ 날짜는 공개 1차 보도로 교차확인해 실제 발생일 기준으로 기입(±1일 차이 시 1차 보도일 우선).
#  ⑤ 중요 수치 포함 — 사상자·부상자 수, 미사일/드론 수, 국제유가 가격·변동폭(%), LNG 물량·비율·손실액, 통항·피격 선박 수 등 핵심 수치를 팩트로 담을 것.
TIMELINE = [
  {"d": "2026-08-04", "q": False,
   "ko": "오만 Al Khasab 인근 호르무즈 해협에서 화물선(탱커)이 미상 발사체(unknown projectile)에 피격(UKMTO 확인) — 미·이란 전쟁 이후 중동 유조선 통항 위험이 최고 수준으로 상승.",
   "en": "A cargo tanker was hit by an unknown projectile in the Strait of Hormuz near Oman's Al Khasab (confirmed by UKMTO) — tanker-shipping risk in the Middle East reaches its highest level since the war began.",
   "ar": "أُصيبت ناقلة شحن بقذيفة مجهولة في مضيق هرمز قرب خصب العُمانية (بتأكيد UKMTO) — ارتفاع خطر ملاحة الناقلات في الشرق الأوسط إلى أعلى مستوياته منذ بدء الحرب."},
  {"d": "2026-08-03", "q": False,
   "ko": "이란 IRGC가 호르무즈 해협 상공에서 미군 MQ-9 리퍼 드론을 격추했다고 주장 — 복수 이란 매체(Press TV·Fars·Mehr 등) 보도, 미국 측은 확인하지 않음.",
   "en": "Iran's IRGC claims it shot down a US MQ-9 Reaper drone over the Strait of Hormuz — reported by multiple Iranian outlets (Press TV, Fars, Mehr); Washington has not confirmed it.",
   "ar": "زعم الحرس الثوري الإيراني إسقاط طائرة أمريكية مسيّرة من طراز MQ-9 ريبر فوق مضيق هرمز — بحسب عدة وسائل إيرانية (برس تي في، فارس، مهر)؛ ولم تؤكّد واشنطن ذلك."},
  {"d": "2026-08-03", "q": False,
   "ko": "이란과 오만이 호르무즈 해협 내 임시 단일 왕복 통행로 신설을 협의(이란 외무부 대변인 바카에이) — 진입은 이란측, 진출은 오만측 경유 방식의 타협안 거론, 해협 통항 관리 방식 변화 모색.",
   "en": "Iran and Oman discuss a temporary single round-trip corridor through the Strait of Hormuz (per Iran's FM spokesman Baqaei) — a compromise routing entry via Iran and exit via Oman, signalling a shift in how the strait is managed.",
   "ar": "تبحث إيران وعُمان إنشاء ممر مؤقت أحادي (ذهاباً وإياباً) عبر مضيق هرمز (بحسب المتحدث باسم الخارجية الإيرانية بقائي) — تسوية بالدخول عبر إيران والخروج عبر عُمان، في مؤشر على تغيّر إدارة المضيق."},
  {"d": "2026-08-03", "q": False,
   "ko": "미·이란, 새 협상 월요일(8/4) 재개 발표 — 트럼프가 대이란 공습 취소에 이어 협상 시작을 예고하고, 이란은 '호르무즈 60일 개방' 양해각서(MoU) 이행을 미국에 촉구. 다만 이란 외무부는 이번 이해가 호르무즈 재개방 '그린라이트'는 아니라며 선을 그어 호르무즈는 여전히 폐쇄. 협상 기대에 국제유가(브렌트) 7%가량 급락해 80달러대.",
   "en": "US and Iran to resume talks Monday (8/4) — after the cancelled strike, Trump signals negotiations will begin and Iran urges Washington to honour a '60-day Hormuz opening' MoU. Iran's foreign ministry stresses the understanding is not a 'green light' to reopen Hormuz, which stays closed; Brent crude falls ~7% into the $80s on de-escalation hopes.",
   "ar": "استئناف المحادثات بين واشنطن وطهران الاثنين (4/8) — بعد إلغاء الضربة، يلمّح ترامب إلى بدء المفاوضات وتحثّ إيران واشنطن على احترام مذكرة تفاهم 'فتح هرمز 60 يوماً'. وتؤكد الخارجية الإيرانية أن التفاهم ليس 'ضوءاً أخضر' لإعادة فتح هرمز الذي يبقى مغلقاً؛ ويهبط خام برنت نحو 7% إلى نطاق الثمانينيات على آمال خفض التصعيد."},
  {"d": "2026-08-01", "q": False, "note": {"ko": "미국시각", "en": "U.S. time", "ar": "بتوقيت أمريكا"},
   "link": ["KBS 뉴스", "https://news.google.com/rss/articles/CBMiW0FVX3lxTE5BbGxRRXpIR042WEkydUs2b2pZRko4MUpURjc3SDZTRFhUTXBFOW5DNEhMQjlqdzdNQWE4elA4MEoxMF85dzB3dnhRTlZVRGxMWXl1bFpycHloWEU?oc=5"],
   "ko": "트럼프, 이란 추가 대규모 공습 전격 취소 발표 — '합의의 윤곽' 마련·이란 등의 보류 요청 수용, 호르무즈 전면 개방과 '핵 위협' 종식을 조건으로 제시.",
   "en": "Trump abruptly cancels a planned large-scale strike on Iran, citing agreed 'parameters of a deal' and Tehran's request for a pause; sets full reopening of Hormuz and ending the 'nuclear threat' as conditions.",
   "ar": "ترامب يلغي فجأة ضربة واسعة مخطّطة على إيران، مشيراً إلى 'معالم اتفاق' وطلب طهران وقفاً؛ ويشترط إعادة فتح هرمز بالكامل وإنهاء 'التهديد النووي'."},
  {"d": "2026-07-30", "q": False,
   "ko": "이집트 최초 피격 — 드론이 지중해 다미에타 항의 선박 2척(가스선)을 타격, 이집트가 확전 경고. 전쟁이 에너지 인프라·역내로 확산되며 이집트가 처음으로 표적이 됨(후티는 관여 부인).",
   "en": "Egypt struck for the first time — a drone hits two (gas) ships at the Damietta Mediterranean port; Egypt warns of escalation. The war widens to energy infrastructure with Egypt targeted for the first time (Houthis deny involvement).",
   "ar": "استهداف مصر لأول مرة — مسيّرة تضرب سفينتين (للغاز) في ميناء دمياط المتوسطي، ومصر تحذّر من التصعيد. تتّسع الحرب لتطال البنية التحتية للطاقة مع استهداف مصر للمرة الأولى (والحوثيون ينفون الضلوع)."},
  {"d": "2026-07-28", "q": False,
   "ko": "사우디아라비아가 이라크 내 친이란 민병대를 겨냥한 미국의 공습에 가담 — 사우디의 참전.",
   "en": "Saudi Arabia joins U.S. strikes on Iran-backed militias in Iraq, marking Riyadh's entry into the war.",
   "ar": "السعودية تنضم إلى الضربات الأمريكية على الميليشيات المدعومة من إيران في العراق، إيذاناً بدخولها الحرب."},
  {"d": "2026-07-27", "q": False,
   "ko": "13일 연속 야간 공습 끝에 미국이 폭격을 중단하고, 이란도 조건부로 공격을 멈춤.",
   "en": "After 13 consecutive nights of strikes, the U.S. halts bombing and Iran conditionally suspends its attacks.",
   "ar": "بعد 13 ليلة متتالية من الضربات، توقف الولايات المتحدة قصفها وتعلّق إيران هجماتها بشروط."},
  {"d": "2026-07-13", "q": False,
   "ko": "트럼프, 호르무즈 해협 봉쇄와 통항 20% 통행료 부과 방침 발표 — 이란은 복수의 걸프국을 타격.",
   "en": "Trump announces a naval blockade of the Strait of Hormuz with a 20% transit toll; Iran strikes multiple Gulf states.",
   "ar": "ترامب يعلن حصاراً بحرياً لمضيق هرمز مع رسم عبور 20%؛ وإيران تضرب عدة دول خليجية."},
  {"d": "2026-07-08", "q": False,
   "ko": "이란이 바레인·쿠웨이트 주둔 미군 시설에 미사일·드론 공격 → 트럼프 '휴전 종료' 선언.",
   "en": "Iran fires missiles and drones at U.S. installations in Bahrain and Kuwait; Trump declares the ceasefire 'over.'",
   "ar": "إيران تطلق صواريخ ومسيّرات على منشآت أمريكية في البحرين والكويت؛ وترامب يعلن انتهاء وقف إطلاق النار."},
  {"d": "2026-07-01", "q": True,
   "ko": "미국·이란 협상단이 카타르에서 중재국과 각각 회동(직접 대화는 없음) — 카타르의 중재 무대 역할 부각.",
   "en": "U.S. and Iranian negotiators meet separately with mediators in Qatar (no direct talks), underscoring Doha's mediation role.",
   "ar": "مفاوضون أمريكيون وإيرانيون يجتمعون منفصلين مع وسطاء في قطر (دون محادثات مباشرة)، ما يؤكد دور الدوحة كوسيط."},
  {"d": "2026-07-01", "q": True,
   "ko": "카타르 LNG 불가항력이 4개월째 지속 — 이탈리아 에디슨 등 일부 계약은 9월까지 연장, 글로벌 LNG 공급 차질 장기화.",
   "en": "Qatar's LNG force majeure enters its fourth month — some contracts (e.g., Italy's Edison) extended into September, prolonging the disruption to global LNG supply.",
   "ar": "القوة القاهرة على الغاز المسال القطري تدخل شهرها الرابع — وتُمدَّد بعض العقود (مثل شركة إديسون الإيطالية) حتى سبتمبر، ما يُطيل اضطراب إمدادات الغاز المسال عالمياً."},
  {"d": "2026-06-28", "q": True,
   "ko": "군사작전 중 파편으로 카타르 국민 1명 사망, 이집트인 1명 부상 — 개전 이후 카타르 내 첫 사망자.",
   "en": "One Qatari national is killed and an Egyptian injured by shrapnel during military operations — the first death inside Qatar since the war began.",
   "ar": "مقتل مواطن قطري وإصابة مصري بشظايا أثناء العمليات العسكرية — أول وفاة داخل قطر منذ بدء الحرب."},
  {"d": "2026-06-25", "q": False,
   "ko": "이란 드론이 호르무즈에서 상선을 타격, 국제 대피 작전이 중단됨.",
   "en": "An Iranian drone strikes a commercial vessel in the Strait of Hormuz, halting international evacuation operations.",
   "ar": "مسيّرة إيرانية تضرب سفينة تجارية في مضيق هرمز، ما يوقف عمليات الإجلاء الدولية."},
  {"d": "2026-06-21", "q": True,
   "ko": "라스라판 바르잔 가스공장 시운전 중 폭발 — 2025년 12월 정비로 가동중단됐다가 이틀 전 재가동한 바르잔 가스처리시설에서 폭발해 13명 사망(인도인 12·파키스탄인 1)·66명 부상·초기 실종 18명. 에너지장관 알카비는 '사보타주·적대행위가 아닌 기술적 사고'로 규정하고 LNG 수출능력에는 영향이 없다고 밝힘.",
   "en": "Explosion during restart at Ras Laffan's Barzan gas plant — the Barzan gas-processing facility, halted since December 2025 for maintenance and restarted two days earlier, explodes, killing 13 (12 Indians, 1 Pakistani), injuring 66 and leaving 18 initially missing. Energy Minister Al Kaabi rules it a technical accident — not sabotage or a hostile act — and says LNG export capacity is unaffected.",
   "ar": "انفجار أثناء إعادة تشغيل مصنع برزان للغاز في رأس لفان — تعرّض مرفق معالجة الغاز في برزان، الذي كان متوقفاً منذ ديسمبر 2025 للصيانة وأُعيد تشغيله قبل يومين، لانفجار أودى بحياة 13 شخصاً (12 هندياً وباكستانياً واحداً) وأصاب 66 وترك 18 في عداد المفقودين مبدئياً. ووصفه وزير الطاقة الكعبي بأنه حادث تقني — لا تخريب ولا عمل عدائي — مؤكداً عدم تأثّر قدرة تصدير الغاز المسال."},
  {"d": "2026-06-20", "q": False,
   "ko": "이란이 레바논 휴전 위반을 주장하며 호르무즈 해협을 다시 봉쇄.",
   "en": "Iran again closes the Strait of Hormuz, alleging violations of the Lebanon ceasefire.",
   "ar": "إيران تغلق مضيق هرمز مجدداً، متّهمةً الطرف الآخر بانتهاك وقف إطلاق النار في لبنان."},
  {"d": "2026-06-17", "q": False,
   "ko": "파키스탄 중재 '이슬라마바드 양해각서(MoU)' 공식 서명 — 트럼프가 베르사유 G7서, 페제시키안이 테헤란서 원격 서명. 전 전선 군사작전 종료·호르무즈 60일 무료 안전통항·3천억 달러 재건기금 포함(핵 문제는 추후 과제).",
   "en": "The Pakistan-brokered 'Islamabad Memorandum' (MoU) is signed — Trump at the Versailles G7, Pezeshkian remotely from Tehran. It ends military operations on all fronts, grants 60 days of free safe passage through Hormuz, and sets up a $300bn reconstruction fund (nuclear issues deferred).",
   "ar": "توقيع 'مذكرة إسلام أباد' بوساطة باكستانية — ترامب في قمة G7 بفرساي وبزشكيان عن بُعد من طهران. تُنهي العمليات العسكرية على كل الجبهات، وتمنح 60 يوماً من العبور الآمن المجاني عبر هرمز، وتُنشئ صندوق إعمار بـ300 مليار دولار (المسألة النووية مؤجّلة)."},
  {"d": "2026-06-14", "q": False,
   "ko": "파키스탄 중재로 잠정 합의 — 호르무즈 재개방, 레바논 휴전, 60일 적대행위 중단 포함.",
   "en": "A Pakistan-mediated interim deal is signed: reopening Hormuz, a Lebanon ceasefire, and a 60-day halt to hostilities.",
   "ar": "توقيع اتفاق مؤقت بوساطة باكستانية يشمل إعادة فتح هرمز ووقف إطلاق النار في لبنان ووقف الأعمال العدائية 60 يوماً."},
  {"d": "2026-06-08", "q": False,
   "ko": "트럼프의 휴전 촉구에 이란과 이스라엘이 상호 군사작전 종료를 발표.",
   "en": "Following Trump's call for a ceasefire, Iran and Israel announce a mutual end to military operations.",
   "ar": "عقب دعوة ترامب لوقف إطلاق النار، تعلن إيران وإسرائيل إنهاءً متبادلاً للعمليات العسكرية."},
  {"d": "2026-05-03", "q": False,
   "ko": "트럼프가 호르무즈 통항 상선을 호위하는 '프로젝트 프리덤'을 발표(5/5 교전으로 일시 중단, 상선 2척 통항 성공).",
   "en": "Trump launches 'Project Freedom' to escort commercial vessels through Hormuz (paused May 5 amid clashes; two vessels transit successfully).",
   "ar": "ترامب يطلق 'مشروع الحرية' لمرافقة السفن التجارية عبر هرمز (عُلّق في 5 مايو بسبب اشتباكات، ونجح عبور سفينتين)."},
  {"d": "2026-04-07", "q": False,
   "ko": "초기 대규모 교전 국면이 끝나고 2주간의 휴전이 성립.",
   "en": "After the initial large-scale fighting phase, a two-week ceasefire takes hold.",
   "ar": "بعد مرحلة القتال الواسع الأولى، يبدأ سريان وقف إطلاق نار لمدة أسبوعين."},
  {"d": "2026-04-01", "q": True,
   "ko": "이란이 순항미사일 3발 발사, 2발 요격되고 1발이 카타르 인근 유조선에 명중 — 인명피해 없음.",
   "en": "Iran fires three cruise missiles; two are intercepted and one hits an oil tanker near Qatar, with no casualties.",
   "ar": "إيران تطلق ثلاثة صواريخ كروز؛ يُعترض اثنان ويصيب ثالث ناقلة نفط قرب قطر دون خسائر بشرية."},
  {"d": "2026-03-25", "q": False,
   "ko": "한국, 카타르 LNG 불가항력 영향 점검 — 산업부는 '카타르 비중이 2026년 약 14%로 낮고 대체 공급이 가능해 수급 문제는 없다'며 모니터링을 지속. 카타르는 한국의 3위 LNG 공급국(전년 716만t/총 4,777만t). 가스공사는 의무비축을 웃도는 재고를 확보했고, 정부는 석탄·원전 발전 확대와 가스발전 축소로 대응.",
   "en": "South Korea assesses the fallout from Qatar's LNG force majeure — the Industry Ministry says supply is secure ('Qatar's share is low at ~14% in 2026 and alternatives are available') while continuing to monitor. Qatar is Korea's third-largest LNG supplier (7.16 of 47.77 million tonnes the prior year). KOGAS holds inventories above mandatory reserves, and the government leans on more coal and nuclear generation while cutting gas-fired output.",
   "ar": "كوريا الجنوبية تقيّم تداعيات القوة القاهرة على الغاز القطري — وزارة الصناعة تقول إن الإمدادات آمنة ('حصة قطر منخفضة عند نحو 14% في 2026 وتتوفّر بدائل') مع مواصلة المراقبة. وقطر ثالث أكبر مورّد للغاز المسال لكوريا (7.16 من أصل 47.77 مليون طن في العام السابق). وتحتفظ كوغاز بمخزونات تفوق الاحتياطي الإلزامي، وتعتمد الحكومة على زيادة توليد الفحم والنووي مع خفض التوليد الغازي."},
  {"d": "2026-03-24", "q": True,
   "ko": "카타르에너지, 라스라판 피해로 LNG 장기계약에 '불가항력(force majeure)' 선언 — 14개 LNG 트레인 중 2개+GTL 1기 손상으로 수출능력 약 17%(연 1,280만t) 상실, 한국·이탈리아·벨기에·중국 4개국 수입에 영향, 연 200억 달러 손실 추정.",
   "en": "QatarEnergy declares force majeure on long-term LNG contracts after the Ras Laffan damage — with 2 of 14 LNG trains and one GTL plant hit, it loses ~17% of export capacity (12.8 mtpa) and affects buyers in South Korea, Italy, Belgium and China; estimated $20bn in lost annual revenue.",
   "ar": "قطر للطاقة تعلن 'القوة القاهرة' على عقود الغاز المسال طويلة الأجل بعد أضرار رأس لفان — مع تضرّر قطارين من أصل 14 ومنشأة GTL واحدة، تفقد نحو 17% من طاقة التصدير (12.8 مليون طن سنوياً) وتتأثّر مشتريات كوريا الجنوبية وإيطاليا وبلجيكا والصين؛ وخسائر سنوية تُقدَّر بـ20 مليار دولار."},
  {"d": "2026-03-23", "q": False,
   "ko": "트럼프가 이란 발전소 공습을 5일간 유예한다고 발표하며 '생산적 대화'를 주장(이란은 직접 대화 부인).",
   "en": "Trump announces a five-day pause on strikes against Iranian power plants, claiming 'productive' talks (Iran denies any direct negotiations).",
   "ar": "ترامب يعلن تعليقاً لخمسة أيام للضربات على محطات الطاقة الإيرانية مدّعياً محادثات 'مثمرة' (وإيران تنفي أي مفاوضات مباشرة)."},
  {"d": "2026-03-19", "q": True,
   "ko": "라스라판 가동중단이 헬륨 공급으로 확산 — 헬륨은 LNG 생산의 부산물이라 LNG가 멈추면 함께 끊겨 세계 헬륨 공급의 약 11%(카타르 물량의 약 30%)가 차질, 반도체 제조 리스크 부각(특히 한국·대만이 최대 노출).",
   "en": "The Ras Laffan shutdown spreads to helium — a byproduct of LNG, so no LNG means no helium — putting ~11% of global helium supply (about 30% of Qatar's 2026 volume) at risk and raising semiconductor-manufacturing risk, with South Korea and Taiwan most exposed.",
   "ar": "توقّف رأس لفان يمتدّ إلى الهيليوم — وهو منتج ثانوي للغاز المسال، فتوقُّف الغاز يوقفه أيضاً — ما يعرّض نحو 11% من الإمداد العالمي للهيليوم (نحو 30% من حجم قطر لعام 2026) للخطر ويرفع مخاطر تصنيع أشباه الموصلات، وكوريا الجنوبية وتايوان الأكثر تعرّضاً."},
  {"d": "2026-03-18", "q": True,
   "ko": "이란이 카타르 라스라판 가스시설을 타격 — LNG 수출 약 17% 차질(복구 3~5년 추정), 카타르는 이란 무관을 24시간 내 추방.",
   "en": "An Iranian strike hits Qatar's Ras Laffan gas facility, disrupting ~17% of LNG exports (repairs estimated at 3–5 years); Qatar expels Iranian attachés within 24 hours.",
   "ar": "ضربة إيرانية تصيب منشأة الغاز في رأس لفان بقطر، معطّلةً نحو 17% من صادرات الغاز المسال (تُقدَّر الإصلاحات بـ3–5 سنوات)؛ وقطر تطرد الملحقين الإيرانيين خلال 24 ساعة."},
  {"d": "2026-03-13", "q": False,
   "ko": "미국, 이란 최대 석유 수출 터미널 카르그섬 공습 — 이란 원유 수출의 대부분(약 90%)을 처리하는 카르그섬이 피격돼 이란 원유 수출·국제유가에 큰 충격(트럼프 '이란 석유경제 핵심 타격' 발표).",
   "en": "U.S. strikes Iran's main oil-export terminal, Kharg Island — the island handling about 90% of Iran's crude exports is hit, a major blow to Iranian oil exports and global oil prices (Trump says it struck the core of Iran's oil economy).",
   "ar": "الولايات المتحدة تضرب جزيرة خرج، المحطة الرئيسية لتصدير النفط الإيراني التي تعالج نحو 90% من صادرات الخام الإيرانية — ما وجّه ضربة كبيرة لصادرات النفط وأسعاره عالمياً (وترامب يقول إنها ضربت قلب الاقتصاد النفطي الإيراني)."},
  {"d": "2026-03-11", "q": True,
   "ko": "카타르가 밤사이 이란의 미사일·드론을 요격.",
   "en": "Qatar intercepts Iranian missiles and drones overnight.",
   "ar": "قطر تعترض صواريخ ومسيّرات إيرانية خلال الليل."},
  {"d": "2026-03-03", "q": True,
   "ko": "이란 미사일이 알우데이드 공군기지에 명중 — 인명피해는 보고되지 않음.",
   "en": "An Iranian missile hits Al Udeid Air Base; no casualties are reported.",
   "ar": "صاروخ إيراني يصيب قاعدة العديد الجوية دون تسجيل خسائر بشرية."},
  {"d": "2026-03-02", "q": True,
   "ko": "이란이 하마드국제공항을 재차 겨냥(요격), 카타르 F-15가 Su-24 폭격기 2대를 격추(첫 공대공 전과), 드론이 라스라판·메사이드 산업지구를 타격 — 이날까지 카타르 내 부상자 누계 21명(대부분 요격 파편).",
   "en": "Iran again targets Hamad International Airport (intercepted); Qatari F-15s down two Su-24 bombers (first air-to-air kills), while drones hit the Ras Laffan and Mesaieed industrial areas — cumulative injuries in Qatar reach 21 by this day (mostly from interception shrapnel).",
   "ar": "إيران تستهدف مطار حمد الدولي مجدداً (تم اعتراضه)؛ ومقاتلات F-15 القطرية تسقط قاذفتي Su-24 (أول إسقاط جوي)، بينما تضرب مسيّرات منطقتي رأس لفان ومسيعيد الصناعيتين — وترتفع الإصابات التراكمية في قطر إلى 21 بحلول هذا اليوم (معظمها من شظايا الاعتراض)."},
  {"d": "2026-02-28", "q": True,
   "ko": "이란 보복 개시 — 카타르에 미사일 66발(대부분 요격, 16명 부상)과 하마드공항 겨냥으로 영공 폐쇄; 알우데이드·바레인 5함대·쿠웨이트 미군기지와 이스라엘도 동시 타격.",
   "en": "Iran's retaliation begins — 66 missiles at Qatar (mostly intercepted, 16 injured) and a strike aimed at Hamad Airport close Qatari airspace; Al Udeid, the Fifth Fleet in Bahrain, U.S. bases in Kuwait, and Israel are hit simultaneously.",
   "ar": "بدء الرد الإيراني — 66 صاروخاً على قطر (اعتُرض معظمها وأُصيب 16) واستهداف مطار حمد يغلقان الأجواء القطرية؛ وتُضرب في الوقت نفسه العديد والأسطول الخامس في البحرين وقواعد أمريكية في الكويت وإسرائيل."},
  {"d": "2026-02-28", "q": False,
   "ko": "미국·이스라엘이 이란 핵·군사시설을 동시 기습 공습(하메네이 사망 보도), 개전일 이란 고위지휘관 48명 이상 피살 — 중동 전쟁 발발.",
   "en": "The U.S. and Israel launch simultaneous surprise strikes on Iran's nuclear and military sites (Khamenei reported killed), with 48+ senior Iranian commanders killed on the opening day — the Middle East war breaks out.",
   "ar": "الولايات المتحدة وإسرائيل تشنّان ضربات مفاجئة متزامنة على مواقع إيران النووية والعسكرية (أنباء عن مقتل خامنئي)، مع مقتل أكثر من 48 قائداً إيرانياً كبيراً في يوم اندلاع الحرب — اندلاع حرب الشرق الأوسط."},
  # ── 2026-02-28~08-04 종합 재정비: 추가 중대사건 + 주체별 피해현황(출처별 편차 병기, 최신 보도 수치) ──
  {"d": "2026-03-01", "q": False,
   "ko": "미군의 이란 미납(Minab) 초등학교 오폭으로 어린이 등 160~175명 사망 보도 — 개전 초 대규모 민간피해 논란.",
   "en": "A US strike hits an elementary school in Minab, Iran, reportedly killing 160–175 people including children — a major early-war civilian-casualty controversy.",
   "ar": "غارة أمريكية تصيب مدرسة ابتدائية في ميناب بإيران، ويُفاد بمقتل 160–175 شخصاً بينهم أطفال — جدل كبير حول ضحايا مدنيين في بداية الحرب."},
  {"d": "2026-03-21", "q": False,
   "ko": "이란, 장거리 탄도미사일로 인도양 디에고가르시아 미·영 기지 공격 시도 — 전선의 지리적 확대.",
   "en": "Iran attempts a long-range ballistic-missile strike on the US–UK base at Diego Garcia in the Indian Ocean — widening the war's geography.",
   "ar": "إيران تحاول ضرب القاعدة الأمريكية–البريطانية في دييغو غارسيا بالمحيط الهندي بصاروخ باليستي بعيد المدى — اتساع رقعة الحرب."},
  {"d": "2026-03-22", "q": True,
   "ko": "카타르 군용헬기 추락으로 7명 사망(카타르군 4명·튀르키예 국적 3명).",
   "en": "A Qatari military helicopter crash kills 7 (4 Qatari soldiers and 3 Turkish nationals).",
   "ar": "تحطّم مروحية عسكرية قطرية يودي بحياة 7 أشخاص (4 جنود قطريين و3 مواطنين أتراك)."},
  {"d": "2026-03-25", "q": False,
   "ko": "이란, 쿠웨이트·바레인·요르단 등 미군 주둔국을 다발 타격 — 걸프 해상안보가 전쟁의 핵심 쟁점으로 부상.",
   "en": "Iran strikes multiple US-hosting states (Kuwait, Bahrain, Jordan) — Gulf maritime security becomes a central issue of the war.",
   "ar": "إيران تضرب عدة دول تستضيف قوات أمريكية (الكويت، البحرين، الأردن) — وأمن الملاحة الخليجي يصبح قضية محورية في الحرب."},
  {"d": "2026-06-06", "q": False,
   "ko": "미·이란 협상 교착 — 240억 달러 규모 이란 동결자산 문제로 평화협상 난항(레자이).",
   "en": "US–Iran talks deadlock over $24 billion in frozen Iranian assets (Rezaei).",
   "ar": "تعثّر محادثات واشنطن–طهران بسبب 24 مليار دولار من الأصول الإيرانية المجمّدة (رضائي)."},
  {"d": "2026-06-07", "q": False,
   "ko": "이란, 이스라엘 북부에 탄도미사일 발사 — 이스라엘은 이란 군사시설 보복 타격.",
   "en": "Iran fires ballistic missiles at northern Israel; Israel retaliates against Iranian military sites.",
   "ar": "إيران تطلق صواريخ باليستية على شمال إسرائيل؛ وإسرائيل تردّ بضرب مواقع عسكرية إيرانية."},
  {"d": "2026-06-11", "q": False,
   "ko": "이란, 호르무즈 해협 폐쇄 발표(1차) — 통항·유가 불안 재점화.",
   "en": "Iran announces closure of the Strait of Hormuz (first time) — reigniting shipping and oil-price turmoil.",
   "ar": "إيران تعلن إغلاق مضيق هرمز (للمرة الأولى) — ما يعيد إشعال اضطراب الملاحة وأسعار النفط."},
  {"d": "2026-06-18", "q": False,
   "ko": "미국, 이란 항구에 대한 해군 봉쇄 해제 — 6/17 잠정합의 이행의 일환.",
   "en": "The US lifts its naval blockade of Iranian ports as part of implementing the June 17 interim deal.",
   "ar": "الولايات المتحدة ترفع الحصار البحري عن الموانئ الإيرانية ضمن تنفيذ اتفاق 17 يونيو المؤقت."},
  {"d": "2026-06-28", "q": False,
   "ko": "트럼프, '합의 위반 시 이란은 더 이상 존재하지 않을 것' 경고 — 양측 공격 중단·상선 통항 허용에 합의.",
   "en": "Trump warns Iran 'would no longer exist' if the deal is violated — both sides agree to halt attacks and allow vessel passage.",
   "ar": "ترامب يحذّر من أن إيران 'لن يبقى لها وجود' حال خرق الاتفاق — والطرفان يتفقان على وقف الهجمات والسماح بمرور السفن."},
  {"d": "2026-07-12", "q": True,
   "ko": "카타르 아버지 아미르(전 국왕) 셰이크 하마드 빈 칼리파 알사니 서거(향년 74) — 1995~2013년 재위, 전쟁 국면 속 국가적 애도(전쟁과 무관한 자연 서거).",
   "en": "Qatar's Father Amir (former ruler) Sheikh Hamad bin Khalifa Al Thani dies at 74 (ruled 1995–2013) — national mourning amid the war (a natural death unrelated to the conflict).",
   "ar": "وفاة الأمير الوالد (الحاكم السابق) الشيخ حمد بن خليفة آل ثاني عن 74 عاماً (حكَم 1995–2013) — حداد وطني وسط الحرب (وفاة طبيعية لا صلة لها بالنزاع)."},
  {"d": "2026-07-18", "q": False,
   "ko": "요르단에서 미군 2명 전사·1명 실종 — 7월 재확전기 미군 인명피해.",
   "en": "Two US servicemembers are killed and one goes missing in Jordan — US losses during the July re-escalation.",
   "ar": "مقتل جنديين أمريكيين وفقدان ثالث في الأردن — خسائر أمريكية خلال تصعيد يوليو."},
  # ── 호르무즈·홍해 해상 주요 사건 + 중재(오만·카타르·파키스탄) 보강 ──
  {"d": "2026-03-02", "q": False,
   "ko": "이란 IRGC, 미·이스라엘 공습 직후 호르무즈 해협 봉쇄 — 브렌트유 100달러 시험 등 글로벌 유가 급등.",
   "en": "Iran's IRGC blocks the Strait of Hormuz right after the US–Israel strikes — Brent crude tests $100 as global oil prices spike.",
   "ar": "الحرس الثوري الإيراني يغلق مضيق هرمز فور الضربات الأمريكية–الإسرائيلية — وخام برنت يلامس 100 دولار مع قفزة أسعار النفط عالمياً."},
  {"d": "2026-07-21", "q": False,
   "ko": "오만·카타르·파키스탄 등 중재국들이 새 정전안을 추진 — 트럼프의 전면전 검토 속 외교로 확전 저지 시도.",
   "en": "Mediators including Oman, Qatar and Pakistan push a new ceasefire proposal — a diplomatic bid to avert all-out war as Trump weighs escalation.",
   "ar": "وسطاء منهم عُمان وقطر وباكستان يدفعون بمقترح هدنة جديد — مسعى دبلوماسي لتفادي حرب شاملة بينما يدرس ترامب التصعيد."},
  {"d": "2026-07-22", "q": False,
   "ko": "후티 반군, 홍해 남부에서 미사일·드론으로 상선 공격 — 바브엘만데브 통항 위협 고조.",
   "en": "Houthi forces attack commercial vessels with missiles and drones in the southern Red Sea — raising the threat to Bab el-Mandeb shipping.",
   "ar": "قوات الحوثي تهاجم سفناً تجارية بالصواريخ والمسيّرات جنوبي البحر الأحمر — ما يرفع التهديد للملاحة في باب المندب."},
  {"d": "2026-07-26", "q": False,
   "ko": "후티 위협으로 사우디의 바브엘만데브 원유 수출이 사실상 제로로 급감, 수에즈 경로로 전환 — 홍해 물류 대혼란.",
   "en": "Houthi threats drive Saudi crude exports via Bab el-Mandeb to near zero, forcing a shift to the Suez route — major Red Sea logistics disruption.",
   "ar": "تهديدات الحوثيين تدفع صادرات النفط السعودية عبر باب المندب إلى ما يقارب الصفر وتحوّلها إلى مسار السويس — اضطراب كبير في ملاحة البحر الأحمر."},
  # ── 중재국(카타르·오만·파키스탄) 개별 주요 중재 활동 ──
  {"d": "2026-03-03", "q": False,
   "ko": "오만, 즉각 정전 촉구하며 '출구(off-ramps)는 있다'고 강조 — 개전 직후 오만의 조기 중재 시동.",
   "en": "Oman calls for an immediate ceasefire, stressing 'off-ramps are available' — Muscat's early mediation push right after the war begins.",
   "ar": "عُمان تدعو إلى وقف فوري لإطلاق النار مؤكّدةً أن 'مخارج متاحة' — تحرّك وساطة عُماني مبكّر فور اندلاع الحرب."},
  {"d": "2026-04-11", "q": False,
   "ko": "파키스탄, '이슬라마바드 회담' 주최 — 샤리프 총리 중재로 미측(JD 밴스 부통령)·이란측(갈리바프 국회의장) 대표단이 21시간·3라운드 협상했으나 합의 불발(이후 미국, 이란 항구 해군 봉쇄).",
   "en": "Pakistan hosts the 'Islamabad Talks' — PM Sharif mediates between the US side (VP JD Vance) and Iran (Speaker Ghalibaf) over 21 hours and three rounds, but they end without a deal (the US then imposes a naval blockade of Iranian ports).",
   "ar": "باكستان تستضيف 'محادثات إسلام أباد' — رئيس الوزراء شريف يتوسّط بين الجانب الأمريكي (نائب الرئيس جي دي فانس) وإيران (رئيس البرلمان قاليباف) على مدى 21 ساعة وثلاث جولات دون التوصّل إلى اتفاق (ثم تفرض واشنطن حصاراً بحرياً على الموانئ الإيرانية)."},
  {"d": "2026-08-02", "q": False,
   "ko": "이란, 오만과의 호르무즈 해협 관련 협상이 '최종 단계'라고 발표 — 오만의 해협 통항 중재 역할 부각.",
   "en": "Iran says its negotiations with Oman over the Strait of Hormuz are 'in the final stages' — underscoring Oman's mediating role over the waterway.",
   "ar": "إيران تعلن أن مفاوضاتها مع عُمان بشأن مضيق هرمز في 'مراحلها النهائية' — ما يبرز دور عُمان الوسيط بشأن الممر المائي."},
  # ── 검증 보강(4~6월 공백): 걸프국 첫 참전·카타르 막후 동향 ──
  {"d": "2026-05-12", "q": False,
   "ko": "UAE의 이란 비밀 공습 드러남 — 월스트리트저널 보도로 UAE가 '2주 휴전' 발표일(4/8) 이란 라반섬 정유시설을 타격한 사실이 확인됨(걸프국의 첫 직접 참전). 이란은 UAE·쿠웨이트에 미사일·드론으로 보복.",
   "en": "UAE's covert strikes on Iran come to light — a Wall Street Journal report confirms the UAE hit Iran's Lavan Island refinery on the day the 'two-week ceasefire' was announced (April 8), marking a Gulf state's first direct entry into the war; Iran had retaliated against the UAE and Kuwait with missiles and drones.",
   "ar": "الكشف عن ضربات إماراتية سرّية على إيران — تقرير لصحيفة وول ستريت جورنال يؤكّد أن الإمارات ضربت مصفاة جزيرة لافان الإيرانية يوم إعلان 'هدنة الأسبوعين' (8 أبريل)، في أول دخول مباشر لدولة خليجية إلى الحرب؛ وكانت إيران قد ردّت على الإمارات والكويت بالصواريخ والمسيّرات."},
  {"d": "2026-06-13", "q": True,
   "ko": "카타르, 라스라판 보호 위해 이란과 '비밀 거래' 의혹 — 워싱턴포스트는 카타르가 개전 직후 이란에 '라스라판 LNG 시설을 공격하지 않으면 자체적으로 가스 생산을 중단하겠다'고 제안했다고 보도(카타르는 전면 부인). 라스라판은 세계 LNG의 약 1/5을 차지.",
   "en": "Qatar's alleged secret deal with Iran to protect Ras Laffan — the Washington Post reports Qatar offered, right after the war began, to halt its own gas output if Iran spared the Ras Laffan LNG complex (Qatar flatly denies it). Ras Laffan supplies about one-fifth of the world's LNG.",
   "ar": "اتفاق سرّي مزعوم بين قطر وإيران لحماية رأس لفان — 'واشنطن بوست' تفيد بأن قطر عرضت، فور اندلاع الحرب، وقف إنتاجها من الغاز إذا امتنعت إيران عن ضرب مجمّع رأس لفان للغاز المسال (قطر تنفي ذلك تماماً). ويوفّر رأس لفان نحو خُمس إنتاج الغاز المسال في العالم."},
]

_TL_MON = {"ko": ["1월","2월","3월","4월","5월","6월","7월","8월","9월","10월","11월","12월"]}

# 타임라인 정리에 사용한 공신력 있는 공개 출처(하단에 작고 연하게 링크로 표기)
TL_SOURCES = [
    ("CFR Global Conflict Tracker", "https://www.cfr.org/global-conflict-tracker"),
    ("Al Jazeera", "https://www.aljazeera.com/"),
    ("CNN", "https://www.cnn.com/"),
    ("Reuters", "https://www.reuters.com/"),
    ("AP News", "https://apnews.com/"),
    ("CNBC", "https://www.cnbc.com/"),
    ("The Peninsula", "https://thepeninsulaqatar.com/"),
    ("Doha News", "https://dohanews.co/"),
    ("Fox Business", "https://www.foxbusiness.com/"),
    ("Gulf News", "https://gulfnews.com/"),
    ("AGBI (Arabian Gulf Business Insight)", "https://www.agbi.com/"),
    ("Stars and Stripes", "https://www.stripes.com/"),
    ("Wikipedia — 2026 Iran war / Iranian strikes on Qatar", "https://en.wikipedia.org/wiki/2026_Iranian_strikes_on_Qatar"),
]

# 국문 기사 판별 힌트(대표 링크 선정: 국문 우선) — 소스명·URL에 한글 또는 국내 매체 도메인.
_KO_LINK_HINTS = ("yna.co.kr", "yonhap", "뉴시스", "newsis", "뉴스1", "news1", "donga", "chosun",
                  "joongang", "hani.co.kr", "khan.co.kr", "mk.co.kr", "hankyung", "ytn", "imbc",
                  "mbc", "sbs.co.kr", "kbs", "jtbc", "chosunbiz", "biz.chosun", "sedaily", "edaily",
                  "fnnews", "mt.co.kr", "머니투데이", "파이낸셜", "연합", "조선", "중앙", "동아",
                  "문화일보", "한겨레", "경향", "서울경제", "이데일리", "naver", ".co.kr")


def _is_korean_link(name, url):
    s = f"{name or ''} {url or ''}"
    if re.search(r"[가-힣]", s):
        return True
    low = s.lower()
    return any(h in low for h in _KO_LINK_HINTS)


def _is_direct_url(url):
    """직접 기사 URL 여부 — 구글뉴스 RSS 리다이렉트가 아니고 255자 이하.
    (엑셀은 하이퍼링크 대상이 255자를 넘으면 데스크톱에서 '복구 필요'로 링크를 제거함.
     구글뉴스 리다이렉트 URL은 340~980자로 이 한도를 넘고, 클릭 시 원문으로 바로 열리지도 않음.)"""
    return (isinstance(url, str) and url.startswith("http")
            and "news.google.com" not in url and len(url) <= 255)


# 사건별 '가장 정통한' 대표 기사(수기 확정 · 국문 우선). 키=(날짜, 본문 내 고유 substring).
# WebSearch로 사건별 정통 기사를 교차확인해 확정. 자동 추출 링크(불투명/라이브블로그)보다 우선 적용.
TL_LINKS = {
    ("2026-07-30", "이집트 최초 피격"): ("파이낸셜뉴스", "https://www.fnnews.com/news/202607300211207230"),
    ("2026-07-27", "13일 연속"): ("뉴스1", "https://www.news1.kr/world/usa-canada/6239002"),
    ("2026-07-13", "20% 통행료"): ("MBC 뉴스", "https://imnews.imbc.com/replay/2026/nwtoday/article/6837176_37012.html"),
    ("2026-07-12", "아버지 아미르"): ("경향신문", "https://www.khan.co.kr/article/202607122307001/"),
    ("2026-07-01", "중재국과 각각 회동"): ("뉴스핌", "https://www.newspim.com/news/view/20260701001464"),
    ("2026-06-28", "첫 사망자"): ("헤럴드경제", "https://biz.heraldcorp.com/article/10790765"),
    ("2026-06-21", "바르잔"): ("뉴시스", "https://www.newsis.com/view/NISX20260622_0003679088"),
    ("2026-04-07", "2주간의 휴전"): ("cpbc", "https://news.cpbc.co.kr/article/1171972"),
    ("2026-03-24", "불가항력"): ("Al Jazeera", "https://www.aljazeera.com/news/2026/3/24/qatarenergy-declares-force-majeure-on-some-lng-contracts"),
    ("2026-03-18", "가스시설을 타격"): ("머니투데이", "https://www.mt.co.kr/world/2026/03/24/2026032423475066614"),
    ("2026-03-02", "F-15"): ("Air Data News", "https://www.airdatanews.com/qatar-confirms-f-15qa-fighters-shot-down-iranian-su-24-bombers/"),
    ("2026-02-28", "이란 보복 개시"): ("뉴스1", "https://www.news1.kr/world/middleeast-africa/6098581"),
    # ── 2차 보강(WebSearch 교차확인, 국문 우선) ──
    ("2026-08-04", "Al Khasab"): ("헤럴드경제", "https://biz.heraldcorp.com/article/10830039"),
    ("2026-08-03", "MQ-9"): ("한국일보", "https://www.hankookilbo.com/news/article/A2026080319580005383"),
    ("2026-08-03", "새 협상 월요일"): ("파이낸셜뉴스", "https://www.fnnews.com/news/202608031017395284"),
    ("2026-07-08", "바레인·쿠웨이트"): ("워싱턴포스트", "https://www.washingtonpost.com/world/2026/07/08/trump-declares-ceasefire-with-iran-has-ended/"),
    ("2026-06-17", "이슬라마바드 양해각서"): ("뉴스핌", "https://www.newspim.com/news/view/20260618001146"),
    ("2026-06-14", "잠정 합의"): ("이투데이", "https://www.etoday.co.kr/news/view/2593353"),
    ("2026-06-08", "상호 군사작전 종료"): ("경향신문", "https://www.khan.co.kr/article/202606082103001/"),
    ("2026-06-07", "이스라엘 북부"): ("헤럴드경제", "https://biz.heraldcorp.com/article/10765539"),
    ("2026-03-22", "헬기 추락"): ("Daily Sabah", "https://www.dailysabah.com/world/mid-east/erdogan-mourns-after-qatar-chopper-crash-kills-7-including-3-turks"),
    ("2026-03-19", "헬륨"): ("이데일리", "https://marketin.edaily.co.kr/News/ReadE?newsId=01889286645388240"),
    ("2026-03-13", "카르그섬"): ("Al Jazeera", "https://www.aljazeera.com/news/2026/3/14/us-attacks-military-sites-on-irans-kharg-island-home-to-vast-oil-facility"),
    ("2026-03-03", "알우데이드"): ("Stars and Stripes", "https://www.stripes.com/theaters/middle_east/2026-03-04/air-base-qatar-missile-20946551.html"),
    ("2026-03-02", "호르무즈 해협 봉쇄"): ("경향신문", "https://www.khan.co.kr/article/202603011702001"),
    ("2026-03-01", "초등학교"): ("한국일보", "https://www.hankookilbo.com/news/article/A2026031115530001932"),
    ("2026-07-01", "4개월째"): ("YTN", "https://www.ytn.co.kr/_ln/0104_202607230722171862"),
    ("2026-06-06", "240억"): ("오마이뉴스", "https://www.ohmynews.com/NWS_Web/View/at_pg.aspx?CNTN_CD=A0003241034"),
    ("2026-04-11", "이슬라마바드 회담"): ("뉴시스", "https://www.newsis.com/view/NISX20260412_0003587397"),
    ("2026-04-01", "순항미사일"): ("헤럴드경제", "https://biz.heraldcorp.com/article/10801417"),
    ("2026-03-11", "밤사이"): ("블록미디어", "https://www.blockmedia.co.kr/archives/1055789"),
    ("2026-07-26", "바브엘만데브 원유"): ("아주경제", "https://www.ajunews.com/view/20260727133426254"),
    ("2026-07-18", "요르단"): ("파이낸셜뉴스", "https://www.fnnews.com/news/202607190628144791"),
    ("2026-06-20", "다시 봉쇄"): ("한국일보", "https://www.hankookilbo.com/news/article/A2026062022180001066"),
    ("2026-06-18", "봉쇄 해제"): ("NPR", "https://www.npr.org/2026/06/18/nx-s1-5863517/trump-iran-deal-blockade-strait-hormuz"),
    ("2026-02-28", "동시 기습"): ("문화일보", "https://www.munhwa.com/article/11571348"),
    ("2026-07-21", "새 정전안"): ("서울경제", "https://www.sedaily.com/article/20075097"),
    ("2026-06-28", "존재하지 않을 것"): ("파이낸셜뉴스", "https://www.fnnews.com/news/202606281305113628"),
    ("2026-06-11", "폐쇄 발표"): ("파이낸셜뉴스", "https://www.fnnews.com/news/202606110818087737"),
    ("2026-03-25", "영향 점검"): ("에너지경제", "https://edata.ekn.kr/article/view/ekn202603250003"),
    ("2026-03-21", "디에고가르시아"): ("다음뉴스", "https://v.daum.net/v/20260322170202511"),
    # ── 잔여분 영문 보강(국문 미확보) ──
    ("2026-08-03", "단일 왕복"): ("globalsecurity", "https://www.globalsecurity.org/wmd/library/news/iran/2026/08/iran-260803-irna05.htm"),
    ("2026-08-02", "최종 단계"): ("Al Jazeera", "https://www.aljazeera.com/news/2026/8/2/iran-says-negotiations-with-oman-over-strait-of-hormuz-in-final-stages"),
    ("2026-07-28", "사우디의 참전"): ("Al Jazeera", "https://www.aljazeera.com/news/2026/7/29/saudi-arabia-us-carry-out-strikes-on-iran-backed-groups-in-iraq"),
    ("2026-07-22", "홍해 남부"): ("CNBC", "https://www.cnbc.com/2026/07/22/houthis-red-sea-bab-el-mandeb-saudi-oil-iran.html"),
    ("2026-06-25", "국제 대피"): ("CNN", "https://www.cnn.com/2026/06/25/middleeast/un-pauses-hormuz-evacuation-after-us-says-iran-behind-attack-intl-latam"),
    ("2026-05-03", "프로젝트 프리덤"): ("CNN", "https://www.cnn.com/2026/05/04/middleeast/project-freedom-hormuz-guide-ships-intl-hnk-ml"),
    ("2026-03-25", "다발 타격"): ("Jerusalem Post", "https://www.jpost.com/middle-east/iran-news/article-902870"),
    ("2026-03-23", "5일간 유예"): ("Stars and Stripes", "https://www.stripes.com/theaters/middle_east/2026-03-23/trump-power-plant-strikes-deadline-21157633.html"),
    ("2026-03-03", "off-ramps"): ("Al Jazeera", "https://www.aljazeera.com/news/2026/3/3/oman-calls-for-immediate-ceasefire-says-off-ramps"),
    # ── 8월 자동수집분(candidates) 직접 원문 교체(구글뉴스 리다이렉트 URL은 340~980자로 엑셀 255자
    #     한도 초과·데스크톱 손상 유발 → WebSearch 교차확인한 안정적 직접 링크로 확정. 국문 우선). ──
    ("2026-08-13", "기름 유출"): ("경향신문", "https://www.khan.co.kr/article/202608131545001/"),
    ("2026-08-13", "59척"): ("ANI News", "https://www.aninews.in/news/world/us/us-forces-redirected-59-vessels-to-ensure-iran-blockade-centcom20260813022108/"),
    ("2026-08-12", "테하마"): ("경향신문", "https://www.khan.co.kr/article/202608122043025/"),
    ("2026-08-12", "국제에너지기구"): ("Business Standard", "https://www.business-standard.com/world-news/iea-slashes-2026-supply-forecast-as-hormuz-reopening-remains-elusive-126081201584_1.html"),
    ("2026-08-11", "최종단계 진전"): ("Middle East Monitor", "https://www.middleeastmonitor.com/20260811-qatar-says-iran-oman-hormuz-talks-reached-advanced-stage-urges-reopening/"),
    ("2026-08-11", "50년간"): ("경향신문", "https://www.khan.co.kr/article/202608112053015/"),
    ("2026-08-10", "메카 협정"): ("경향신문", "https://www.khan.co.kr/article/202608092045005/"),
    ("2026-08-10", "모카"): ("Al Jazeera", "https://www.aljazeera.com/news/2026/8/10/houthis-renew-missile-and-drone-attacks-on-yemens-port-of-al-makha"),
    ("2026-08-09", "은밀 출국"): ("워싱턴포스트", "https://www.washingtonpost.com/national-security/2026/08/10/trump-flew-secrecy-amid-iran-threat-air-force-one-became-decoy/"),
    ("2026-08-01", "공습 전격 취소"): ("파이낸셜뉴스", "https://www.fnnews.com/news/202608021138195895"),
    ("2026-05-12", "라반섬"): ("아시아경제", "https://www.asiae.co.kr/article/2026051209495889912"),
    ("2026-06-13", "비밀 거래"): ("뉴스1", "https://www.news1.kr/world/middleeast-africa/6196368"),
}


def _pick_tl_link(e, lang="ko"):
    """엔트리의 대표 기사 링크 (name, url). 수기 확정(TL_LINKS) 우선, 그다음 엔트리 link/links.
    국문 페이지는 국문 기사 우선, 그 외는 영문 우선. 없으면 None."""
    d, ko = e.get("d", ""), e.get("ko", "")
    for (kd, sub), v in TL_LINKS.items():
        if kd == d and sub in ko:
            return (v[0], v[1])
    lk = e.get("link")
    if isinstance(lk, str) and lk.startswith("http"):
        return ("", lk)
    if isinstance(lk, (list, tuple)) and len(lk) == 2 and str(lk[1]).startswith("http"):
        return (lk[0], lk[1])
    good = [(x[0], x[1]) for x in (e.get("links") or [])
            if isinstance(x, (list, tuple)) and len(x) == 2 and isinstance(x[1], str) and x[1].startswith("http")]
    if not good:
        return None
    # 직접 기사 URL(구글뉴스 RSS 리다이렉트 아님·255자 이하)을 우선 — 엑셀 하이퍼링크 255자 제한 회피 및
    #   불투명·불안정한 구글뉴스 리다이렉트 대신 안정적인 원문 링크 사용(가능할 때). 없으면 기존 목록 사용.
    direct = [g for g in good if _is_direct_url(g[1])]
    pool = direct or good
    ko = [g for g in pool if _is_korean_link(*g)]
    non = [g for g in pool if not _is_korean_link(*g)]
    order = (ko or non) if lang == "ko" else (non or ko)
    return order[0]


def _timeline_rows(lang="ko"):
    L = LANG.get(lang, LANG["ko"])
    # 날짜별 그룹화 — 같은 날짜는 날짜·점(dot)을 한 번만, 그 아래 해당 사건들을 나열.
    groups = []
    for e in _timeline_entries():
        if groups and groups[-1][0] == e["d"]:
            groups[-1][1].append(e)
        else:
            groups.append((e["d"], [e]))
    rows = []
    for d, items in groups:
        y, m, dd = d.split("-")
        mi, di = int(m), int(dd)
        if lang == "ko":
            datestr = f'<span class="tly">{y}</span><span class="tlmd">{mi}월 {di}일</span>'
        else:
            datestr = f'<span class="tly">{y}</span><span class="tlmd">{mi:02d}/{di:02d}</span>'
        item_html = []
        for e in items:
            note = e.get("note", {}).get(lang, "") if e.get("note") else ""
            note_html = f' <span class="tlnote">({esc(note)})</span>' if note else ""
            qbadge = f'<span class="tlq">{esc(L["tl_q"])}</span>' if e.get("q") else ""
            lk = _pick_tl_link(e, lang)
            link_html = (f'<a class="tllink" href="{esc(lk[1])}" target="_blank" rel="noopener" '
                         f'title="{esc(lk[0] or L["tl_head"])}">↗</a>') if lk else ""
            item_html.append(
                f'<div class="tlitem{" q" if e.get("q") else ""}">'
                f'<span class="tltext">{qbadge}{esc(e.get(lang) or e.get("ko"))}{note_html}</span>'
                f'{link_html}</div>')
        rows.append(
            f'<div class="tlrow"><div class="tldot"></div>'
            f'<div class="tldate">{datestr}</div>'
            f'<div class="tlbody">{"".join(item_html)}</div></div>')
    return '<div class="tlwrap">' + "".join(rows) + '</div>'

def _timeline_sources_html(lang="ko"):
    L = LANG.get(lang, LANG["ko"])
    items = " · ".join(
        f'<a href="{esc(u)}" target="_blank" rel="noopener">{esc(n)}</a>' for n, u in TL_SOURCES)
    return (f'<div class="tlsrc"><span class="tlsrc-l">{esc(L["tl_src_label"])}</span> {items}'
            f'<div class="tlsrc-n">{esc(L["tl_src_note"])}</div></div>')

def timeline_ref(lang="ko"):
    # 별도 버튼 대신 '모니터링 부문' 박스 안에 참고 링크로 삽입 (본문과 동일 크기, 언어버튼 색)
    L = LANG.get(lang, LANG["ko"])
    url = f"{SITE_BASE}timeline-{lang}.html"
    bgurl = f"{SITE_BASE}background-{lang}.html"
    return (f'<span class="tldiv"></span>'
            f'<span class="tlref">📌 {esc(L["tl_tag"])}: '
            f'{esc(L.get("tl_pre", ""))}'          # 링크 아닌 일반 텍스트 접두(예: '2026 중동 전쟁 ')
            f'<a class="tlchip" href="{esc(url)}" target="_blank" rel="noopener">'
            f'{esc(L["tl_link"])}<span class="arr">→</span></a>'
            f'<a class="tlchip" href="{esc(bgurl)}" target="_blank" rel="noopener">'
            f'{esc(L["bg_link"])}<span class="arr">→</span></a></span>')

def _tl_asof(lang="ko"):
    """타임라인 '오늘(다운로드 시점) 기준' 표기 — 누적 자료임을 제목에 명시."""
    d = datetime.now(TZ)
    if lang == "en":
        return f"as of {d.year}-{d.month:02d}-{d.day:02d}"
    if lang == "ar":
        return f"حتى {d.year}-{d.month:02d}-{d.day:02d}"
    return f"{d.year}. {d.month}. {d.day}. 기준"


# ───────────────────── 타임라인 자동 후보 추출(검증 게이트) ─────────────────────
# 매 회차 파이프라인에서 '판세를 바꾼 중대사건' 후보만 뽑아 timeline_candidates.json에 적재.
# 자동 확정이 아니라 '검토 대기' 상태로 쌓고, 사람이 확인 후 TIMELINE(하드코딩)에 확정 반영.
CANDS_FILE = "timeline_candidates.json"


def _tl_norm(s):
    return re.sub(r"\s+", "", (s or "")).lower()[:24]


def gemini_timeline_candidates(pool, win_label):
    """이번 회차 기사에서 타임라인급 중대사건 후보를 검증 게이트로 추출. 반환 리스트(없으면 [])."""
    if not pool:
        return []
    lines = []
    for i, x in enumerate(pool[:72]):
        d = x["dt"].astimezone(TZ).strftime("%Y-%m-%d %H:%M")
        desc = (x.get("desc") or "")[:DESC_MAX]
        lines.append(f"{i}: ({x['source']}, {d}) {x['title']} :: {desc}")
    exist = "; ".join(f"{e['d']}:{_tl_norm(e.get('ko'))}" for e in TIMELINE)
    prompt = (
        "당신은 '중동전쟁 타임라인' 편집자입니다. 아래 [기사 목록]에서 **'전쟁의 판세를 바꾼 중대 사건'만** 타임라인 후보로 추출하세요. "
        "포함: 개전·주요 피격(카타르 본토·에너지시설·미군기지 등)·정전/휴전/합의·확전·대형 에너지 차질(LNG·유가)·중대 인명피해·해협 봉쇄/통항 변화·주요 외교 합의, "
        "그리고 **주체별 피해·손실 현황**(카타르·미군·이란·이스라엘·기타국의 사상자·시설·함정·항공기·에너지 차질 등)과 **GCC 국가들의 주요 발표·공동성명**(특정 중대사건 직후 나오는 것) 등 판세를 바꾼/중대 진전 사건. "
        "제외: 일상적 논평·분석·전망·소규모 반복 기사·단순 시황·이미 타임라인에 있는 사건. "
        "【검증 게이트】① 반드시 [기사 목록]에 근거가 있는 것만(창작 절대 금지). ② 둘 이상 매체 또는 1차·공식 소스로 확인되면 verified=true. "
        "③ 한 매체·당사국의 미확인 '주장'이면 verified=false로 표시하고 본문을 '…라고 주장'처럼 귀속 서술. ④ 애매하면 넣지 말 것(정밀도 우선). "
        "【피해 수치는 '사건'과 함께 — 단순 집계 스냅샷 금지】 타임라인은 **핵심 사건이 발생한 시점**만 기록합니다. 카타르·미군·이란·이스라엘·기타국의 사상자·시설·함정·항공기·에너지 차질 등 피해 수치는 **그 피해를 낸 실제 사건 항목 안에 함께** 담으세요(예: '○○ 피격으로 △△명 사망'). "
        "**사건 없이 단순히 누계·집계·현황만 발표된 것은 타임라인에 넣지 마세요**(예: 'X일 기준 사망 누계 N명 집계' 같은 스냅샷·집계 발표는 제외). 수치는 그 사건 시점의 최신 보도치를 쓰되, 출처가 집계한 누계치는 그대로 인용하고 **여러 보도를 직접 합산하지 마세요**(이중집계 방지). 유가 변동폭(%)·미사일/드론 수 등 핵심 수치도 사건과 함께 포함. "
        "【빈도】 매 회차 루틴이 아니라, 특정 중대사건 이후 유의미한 진전·수치 갱신이 있을 때만 추가하세요. 이미 타임라인에 있는 피해·수치와 사실상 동일하면 재등록 금지, 수치가 유의미하게 바뀐 경우에만 새 항목. "
        "【중복 금지】 아래 [기존 타임라인]과 같은 사건(날짜·내용)이면 절대 넣지 마세요.\n"
        f"[기존 타임라인] {exist}\n"
        "각 후보는 한국어(ko) 개조식·명사형('-함/-됨/-임') 1문장 + 동일 내용의 영어(en)·아랍어(ar) 번역을 함께 담으세요(3개 언어 페이지에 바로 표기됨). "
        "가능하면 'headline — detail' 형태로 핵심 헤드라인과 상세를 ' — '로 구분(수치 포함). 카타르 직접 관련이면 q=true. confidence는 high(복수·1차 확인)/med/low(단일·미확인) 중 하나. "
        "출력은 오직 JSON: {\"cands\":[{\"d\":\"YYYY-MM-DD\",\"ko\":\"...\",\"en\":\"...\",\"ar\":\"...\",\"q\":true,\"verified\":true,\"confidence\":\"high\",\"ids\":[0,1]}]} (없으면 {\"cands\":[]}).\n\n"
        f"[커버기간] {win_label}\n[기사 목록]\n" + "\n".join(lines))
    out = gemini_generate(prompt, json_mode=True)
    if not out:
        return []
    try:
        cs = json.loads(out).get("cands") or []
    except Exception as ex:
        print(f"[warn] timeline cands parse failed: {ex}")
        return []
    res = []
    for c in cs[:8]:
        if not isinstance(c, dict):
            continue
        d = (c.get("d") or "").strip()[:10]
        ko = _clean_bullet(c.get("ko") or "")
        if not re.match(r"\d{4}-\d{2}-\d{2}$", d) or not ko:
            continue
        links, seen = [], set()
        for i in (c.get("ids") or [])[:3]:
            if isinstance(i, int) and 0 <= i < len(pool):
                u = pool[i].get("link")
                if u and u not in seen:
                    seen.add(u)
                    links.append((pool[i].get("source", ""), u))
        res.append({"d": d, "ko": ko,
                    "en": _clean_bullet(c.get("en") or ""), "ar": _clean_bullet(c.get("ar") or ""),
                    "q": bool(c.get("q")), "verified": bool(c.get("verified")),
                    "confidence": (c.get("confidence") or "med"), "links": links})
    return res


def _load_candidates():
    if not os.path.exists(CANDS_FILE):
        return []
    try:
        c = json.load(open(CANDS_FILE, encoding="utf-8"))
        return c if isinstance(c, list) else []
    except Exception:
        return []


def _timeline_entries():
    """확정 TIMELINE(하드코딩) + 자동 추출 후보(timeline_candidates.json)를 합쳐 날짜 내림차순 정렬(중복 제거).
    자동 후보는 검토 없이 바로 타임라인에 반영되며, 빼야 할 항목은 후보 파일에서 제거."""
    seen = {(e["d"], _tl_norm(e.get("ko"))) for e in TIMELINE}
    merged = list(TIMELINE)
    for c in _load_candidates():
        k = (c.get("d", ""), _tl_norm(c.get("ko")))
        if not c.get("d") or not c.get("ko") or k in seen:
            continue
        seen.add(k)
        merged.append({"d": c["d"], "ko": c.get("ko", ""),
                       "en": c.get("en") or c.get("ko", ""), "ar": c.get("ar") or c.get("ko", ""),
                       "q": bool(c.get("q")), "links": c.get("links") or []})
    merged.sort(key=lambda e: e["d"], reverse=True)
    return merged


def merge_timeline_candidates(new_cands, run_label):
    """새 후보를 timeline_candidates.json에 병합. 기존 TIMELINE(확정)·기존 후보와 중복 제거,
    이미 TIMELINE에 확정된 후보는 자동 제거(pending→확정 시 목록에서 빠짐)."""
    existing = []
    if os.path.exists(CANDS_FILE):
        try:
            existing = json.load(open(CANDS_FILE, encoding="utf-8"))
            if not isinstance(existing, list):
                existing = []
        except Exception:
            existing = []
    tl_keys = {(e["d"], _tl_norm(e.get("ko"))) for e in TIMELINE}
    existing = [e for e in existing if (e.get("d", ""), _tl_norm(e.get("ko"))) not in tl_keys]  # 확정된 건 후보에서 제거
    have = {(e.get("d", ""), _tl_norm(e.get("ko"))) for e in existing} | tl_keys
    added = 0
    for c in new_cands:
        key = (c["d"], _tl_norm(c["ko"]))
        if key in have:
            continue
        have.add(key)
        c2 = dict(c)
        c2["first_seen"] = run_label
        c2["status"] = "pending"
        existing.append(c2)
        added += 1
    existing.sort(key=lambda e: e.get("d", ""), reverse=True)
    # 상한 없음(사용자 요청): 중요한 사건이 건수 제한에 밀려 빠지지 않도록 후보를 전부 보존한다.
    try:
        with open(CANDS_FILE, "w", encoding="utf-8") as fh:
            json.dump(existing, fh, ensure_ascii=False, indent=1)
    except Exception as ex:
        print(f"[warn] write candidates failed: {ex}")
    print(f"[info] timeline candidates: +{added} new, {len(existing)} pending")
    return existing


def _render_timeline_pending(lang):
    """검토 대기 후보 블록(국문 페이지에만 노출 — 미확정·검토용). 확정 전까지 공식 타임라인과 분리."""
    if lang != "ko" or not os.path.exists(CANDS_FILE):
        return ""
    try:
        cands = json.load(open(CANDS_FILE, encoding="utf-8"))
    except Exception:
        return ""
    if not cands:
        return ""
    rows = ""
    for c in cands[:40]:
        badge = {"high": "높음", "med": "보통", "low": "낮음"}.get(c.get("confidence", "med"), "보통")
        vflag = "검증" if c.get("verified") else "미확인 주장"
        qb = "🇶🇦 " if c.get("q") else ""
        chips = "".join(f'<a href="{esc(u)}" target="_blank" rel="noopener">↗ {esc(s)}</a>'
                        for s, u in (c.get("links") or []) if u)
        rows += (f'<li><b>{esc(c.get("d", ""))}</b> {qb}{esc(c.get("ko", ""))} '
                 f'<span class="cbadge">신뢰 {badge}·{vflag}</span> {chips}</li>')
    return ('<details class="tlpending"><summary>🕒 검토 대기 후보 (자동 추출·미확정 — 확인 후 타임라인 확정) · '
            f'{len(cands)}건</summary><ul>{rows}</ul>'
            '<div class="pnote">※ 매 회차 자동 추출된 후보이며, 검증·확정 전까지는 공식 타임라인이 아닙니다.</div></details>')


# ───────────────────── 주요국 피해현황 대시보드(타임라인 상단) ─────────────────────
CAS_HEAD = {"ko": "🛑 중동 전쟁 주요국 피해현황",
            "en": "🛑 Middle East War — Casualty Status by Major Party",
            "ar": "🛑 حصيلة الخسائر لدى الأطراف الرئيسية في حرب الشرق الأوسط"}
CAS_ASOF = {"ko": "2026년 7월 말 기준 · 출처별 편차",
            "en": "as of late July 2026 · figures vary by source",
            "ar": "حتى أواخر يوليو 2026 · تتفاوت الأرقام حسب المصدر"}
CAS_NOTE = {"ko": "※ 분쟁 특성상 수치는 출처마다 크게 달라 저~고 범위로 병기하며, 각 항목의 출처를 카드 하단에 표기함.",
            "en": "※ In active conflict, figures vary widely by source; low–high ranges are shown, with each card's source noted below it.",
            "ar": "※ في النزاعات النشطة تتفاوت الأرقام كثيراً حسب المصدر؛ تُعرض نطاقات دنيا–عليا مع ذكر مصدر كل بطاقة أسفلها."}
CAS_SRC = {"ko": "출처", "en": "Source", "ar": "المصدر"}
CAS_CARDS = [
    {"actor": {"ko": "🇮🇷 이란", "en": "🇮🇷 Iran", "ar": "🇮🇷 إيران"},
     "stats": {"ko": ["사망 — 군 1,800~7,650 · 민간 1,701~3,636", "고위지휘관 48~52명 피살", "부상 4,200~15,000"],
               "en": ["Killed — 1,800–7,650 mil. · 1,701–3,636 civ.", "48–52 senior commanders killed", "4,200–15,000 wounded"],
               "ar": ["قتلى — 1,800–7,650 عسكري · 1,701–3,636 مدني", "مقتل 48–52 قائداً كبيراً", "4,200–15,000 جريح"]},
     "src": ("Al Jazeera live tracker", "https://www.aljazeera.com/news/2026/4/1/us-israel-attacks-on-iran-death-toll-and-injuries-live-tracker")},
    {"actor": {"ko": "🇮🇱 이스라엘", "en": "🇮🇱 Israel", "ar": "🇮🇱 إسرائيل"},
     "stats": {"ko": ["민간 사망 28"], "en": ["28 civilians killed"], "ar": ["28 مدنياً قتيلاً"]},
     "src": ("militaryspend.org", "https://militaryspend.org/iran-war-casualties")},
    {"actor": {"ko": "🇺🇸 미국(군)", "en": "🇺🇸 United States (military)", "ar": "🇺🇸 الولايات المتحدة (عسكري)"},
     "stats": {"ko": ["전사 18~20 · 부상 624", "실종 0~1"],
               "en": ["18–20 troops killed · 624 wounded", "0–1 missing"],
               "ar": ["18–20 جندياً قتيلاً · 624 جريحاً", "0–1 مفقود"]},
     "src": ("CFR Global Conflict Tracker", "https://www.cfr.org/global-conflict-tracker/conflict/confrontation-between-united-states-and-iran")},
    {"actor": {"ko": "🇱🇧 레바논", "en": "🇱🇧 Lebanon", "ar": "🇱🇧 لبنان"},
     "stats": {"ko": ["민간 사망 4,328 · 부상 12,229 (3/2 이후)", "헤즈볼라 전사 1,000~2,500"],
               "en": ["4,328 civilians killed · 12,229 wounded (since Mar 2)", "1,000–2,500 Hezbollah fighters killed"],
               "ar": ["4,328 مدنياً قتيلاً · 12,229 جريحاً (منذ 2 مارس)", "1,000–2,500 من مقاتلي حزب الله"]},
     "src": ("Lebanon MoH · militaryspend", "https://militaryspend.org/iran-war-casualties")},
    {"actor": {"ko": "🇶🇦 카타르", "en": "🇶🇦 Qatar", "ar": "🇶🇦 قطر"},
     "stats": {"ko": ["사망 21 (헬기 7 · 라스라판 폭발 13+ · 민간 1)", "부상 103+ · 피격 미사일 66발(2/28)", "LNG 수출 약 17% 차질(복구 3~5년)"],
               "en": ["21 killed (helicopter 7 · Ras Laffan blast 13+ · civilian 1)", "103+ injured · 66 missiles fired (Feb 28)", "~17% of LNG exports disrupted (3–5 yrs)"],
               "ar": ["21 قتيلاً (مروحية 7 · انفجار رأس لفان 13+ · مدني 1)", "103+ جريح · 66 صاروخاً (28 فبراير)", "تعطّل ~17% من صادرات الغاز (3–5 سنوات)"]},
     "src": ("Wikipedia: 2026 Iranian strikes on Qatar", "https://en.wikipedia.org/wiki/2026_Iranian_strikes_on_Qatar")},
    {"actor": {"ko": "🌐 전체 · 걸프국", "en": "🌐 Overall · Gulf states", "ar": "🌐 الإجمالي · دول الخليج"},
     "stats": {"ko": ["전체 사망(추정) 8,976~18,310", "걸프국 합계 43~51(카타르 포함)", "제3국민 10~45"],
               "en": ["Total killed (est.) 8,976–18,310", "Gulf states 43–51 (incl. Qatar)", "Third-country nationals 10–45"],
               "ar": ["إجمالي القتلى (تقديري) 8,976–18,310", "دول الخليج 43–51 (مع قطر)", "رعايا دول أخرى 10–45"]},
     "src": ("militaryspend.org", "https://militaryspend.org/iran-war-casualties")},
]


def _render_casualty_dashboard(lang="ko"):
    head = CAS_HEAD.get(lang, CAS_HEAD["ko"])
    asof = CAS_ASOF.get(lang, CAS_ASOF["ko"])
    note = CAS_NOTE.get(lang, CAS_NOTE["ko"])
    slbl = CAS_SRC.get(lang, CAS_SRC["ko"])
    cards = ""
    for c in CAS_CARDS:
        actor = c["actor"].get(lang, c["actor"]["ko"])
        lis = "".join(f"<li>{esc(x)}</li>" for x in c["stats"].get(lang, c["stats"]["ko"]))
        sname, surl = c["src"]
        cards += (f'<div class="cascard"><div class="ca">{esc(actor)}</div><ul>{lis}</ul>'
                  f'<div class="csrc">{esc(slbl)}: <a href="{esc(surl)}" target="_blank" rel="noopener">{esc(sname)}</a></div></div>')
    return (f'<div class="casdash"><div class="casdash-h">{esc(head)} '
            f'<span class="casdash-asof">({esc(asof)})</span></div>'
            f'<div class="casdash-note">{esc(note)}</div>'
            f'<div class="casgrid">{cards}</div></div>')


def render_timeline_page(lang="ko"):
    L = LANG.get(lang, LANG["ko"])
    home = SITE_BASE if lang == "ko" else f"{SITE_BASE}{lang}.html"
    # 엑셀 내보내기용 데이터(사건 텍스트를 ' — ' 기준으로 제목/상세 분리) — 확정+자동후보 병합분
    tldata = []
    for e in _timeline_entries():
        txt = e.get(lang) or e.get("ko")
        parts = txt.split(" — ", 1)
        lk = _pick_tl_link(e, lang)
        tldata.append({"iso": e["d"], "q": 1 if e.get("q") else 0,
                       "title": parts[0].strip(), "detail": (parts[1].strip() if len(parts) > 1 else ""),
                       "link": (lk[1] if lk else "")})
    cfg = {
        "data": tldata,
        "c_date": L["tl_c_date"], "c_cat": L["tl_c_cat"], "c_event": L["tl_c_event"], "c_detail": L["tl_c_detail"],
        "c_link": L["tl_c_link"], "go": L["tl_link_go"],
        "catq": L["tl_q"], "catgen": L["tl_cat_gen"],
        "fname": L["tl_fname"], "sheet": L["tl_sheet"],
        # 타임라인은 2026.2.28. 발발 이후 누적 자료 → 제목에 '다운로드 시점(오늘) 기준' 표기
        "head": L["tl_head"] + " · " + _tl_asof(lang),
        "date": datetime.now(TZ).strftime("%Y%m%d"),   # 다운로드 파일명 날짜 접미사(_YYYYMMDD)
        "widths": [13, 9, 39, 54, 11],
    }
    tlscript = _TL_SCRIPT.replace("__CFG__", json.dumps(cfg, ensure_ascii=False))
    return TIMELINE_PAGE.format(
        dir=L["dir"], htmllang=L["html"], title=esc(L["tl_head"]),
        tag=esc(L["tl_tag"]), head=esc(L["tl_head"]), note=esc(L["tl_note"]),
        rows=_timeline_rows(lang), sources=_timeline_sources_html(lang),
        back=esc(L["tl_back"]), home=esc(home),
        f_all=esc(L["tl_all"]), f_qonly=esc(L["tl_qonly"]), f_qex=esc(L["tl_qex"]), dl=esc(L["tl_dl"]),
        tlscript=tlscript)


# 타임라인 필터 + 인쇄 최적화 XLSX(순수 클라이언트, 라이브러리·서버 불필요) 생성 스크립트
_TL_SCRIPT = r"""(function(){
var CFG=__CFG__;var cur='all';
var rows=Array.prototype.slice.call(document.querySelectorAll('.tlwrap .tlrow'));
function applyFilter(f){cur=f;rows.forEach(function(r){
var items=r.querySelectorAll('.tlitem');var vis=0;
Array.prototype.forEach.call(items,function(it){var q=it.classList.contains('q');var show=(f==='all')||(f==='q'&&q)||(f==='ex'&&!q);it.style.display=show?'':'none';if(show)vis++;});
r.style.display=vis?'':'none';});
Array.prototype.forEach.call(document.querySelectorAll('.tlfbtn'),function(b){b.classList.toggle('on',b.getAttribute('data-f')===f);});}
Array.prototype.forEach.call(document.querySelectorAll('.tlfbtn'),function(b){b.addEventListener('click',function(){applyFilter(b.getAttribute('data-f'));});});
// ---- 순수 JS XLSX(무압축 ZIP) ----
var crcT=(function(){var t=[];for(var n=0;n<256;n++){var c=n;for(var k=0;k<8;k++){c=(c&1)?(0xEDB88320^(c>>>1)):(c>>>1);}t[n]=c>>>0;}return t;})();
function crc32(b){var c=0xFFFFFFFF;for(var i=0;i<b.length;i++){c=crcT[(c^b[i])&0xFF]^(c>>>8);}return (c^0xFFFFFFFF)>>>0;}
function SB(s){return new TextEncoder().encode(s);}
function u16(n){return [n&0xFF,(n>>8)&0xFF];}function u32(n){return [n&0xFF,(n>>8)&0xFF,(n>>16)&0xFF,(n>>24)&0xFF];}
function zip(files){var parts=[],cen=[],off=0;
files.forEach(function(f){var nm=SB(f.name),crc=crc32(f.data),sz=f.data.length;
var lh=new Uint8Array([].concat(u32(0x04034b50),u16(20),u16(0),u16(0),u16(0),u16(0),u32(crc),u32(sz),u32(sz),u16(nm.length),u16(0)));
parts.push(lh,nm,f.data);
cen.push(new Uint8Array([].concat(u32(0x02014b50),u16(20),u16(20),u16(0),u16(0),u16(0),u16(0),u32(crc),u32(sz),u32(sz),u16(nm.length),u16(0),u16(0),u16(0),u16(0),u32(0),u32(off))),nm);
off+=lh.length+nm.length+f.data.length;});
var cstart=off,csz=0;cen.forEach(function(x){csz+=x.length;});
var end=new Uint8Array([].concat(u32(0x06054b50),u16(0),u16(0),u16(files.length),u16(files.length),u32(csz),u32(cstart),u16(0)));
var all=parts.concat(cen,[end]),tot=all.reduce(function(a,x){return a+x.length;},0),out=new Uint8Array(tot),p=0;
all.forEach(function(x){out.set(x,p);p+=x.length;});return out;}
function X(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}
function col(c){var s='';c++;while(c>0){var m=(c-1)%26;s=String.fromCharCode(65+m)+s;c=Math.floor((c-1)/26);}return s;}
function cel(r,c,v,st){return '<c r="'+col(c)+r+'" t="inlineStr" s="'+st+'"><is><t xml:space="preserve">'+X(v)+'</t></is></c>';}
function buildXlsx(headers,body){
var lc=col(headers.length-1);
var hyper=[];   // 워크시트 관계 기반 하이퍼링크(HYPERLINK() 255자 제한이 없어 긴 구글뉴스 URL도 #VALUE! 없이 클릭 이동)
var sd='<row r="1" ht="24" customHeight="1">'+cel(1,0,CFG.head,'3')+'</row>';   // 최상단 제목 행(중동 전쟁 타임라인)
sd+='<row r="2">';headers.forEach(function(h,i){sd+=cel(2,i,h,'1');});sd+='</row>';
body.forEach(function(row,ri){var r=ri+3;sd+='<row r="'+r+'">';row.forEach(function(v,ci){
  // 데스크톱 엑셀은 하이퍼링크 대상이 255자를 넘으면 '복구 필요'로 파일을 손상 처리 → 링크 제거.
  //   255자 이하만 관계형 하이퍼링크로 걸고, 초과분은 안전하게 빈 셀로(웹 페이지의 ↗ 링크는 그대로 동작).
  if(v&&typeof v==='object'&&v.link&&v.link.length<=255){hyper.push({ref:col(ci)+r,url:v.link});sd+=cel(r,ci,CFG.go,'4');}
  else if(v&&typeof v==='object'&&v.link){sd+=cel(r,ci,'','2');}
  else{sd+=cel(r,ci,v,'2');}
});sd+='</row>';});
var cols='<cols>';CFG.widths.forEach(function(w,i){cols+='<col min="'+(i+1)+'" max="'+(i+1)+'" width="'+w+'" customWidth="1"/>';});cols+='</cols>';
var lr=body.length+2;
var hl=hyper.length?('<hyperlinks>'+hyper.map(function(h,k){return '<hyperlink ref="'+h.ref+'" r:id="rId'+(k+1)+'"/>';}).join('')+'</hyperlinks>'):'';
var srels=hyper.length?('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'+hyper.map(function(h,k){return '<Relationship Id="rId'+(k+1)+'" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="'+X(h.url)+'" TargetMode="External"/>';}).join('')+'</Relationships>'):'';
var sheet='<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheetPr><pageSetUpPr fitToPage="1"/></sheetPr><dimension ref="A1:'+lc+lr+'"/><sheetViews><sheetView workbookViewId="0"><pane ySplit="2" topLeftCell="A3" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><sheetFormatPr defaultRowHeight="15"/>'+cols+'<sheetData>'+sd+'</sheetData><autoFilter ref="A2:'+lc+lr+'"/><mergeCells count="1"><mergeCell ref="A1:'+lc+'1"/></mergeCells>'+hl+'<pageMargins left="0.5" right="0.5" top="0.6" bottom="0.6" header="0.3" footer="0.3"/><pageSetup paperSize="9" orientation="portrait" fitToWidth="1" fitToHeight="0"/></worksheet>';
var styles='<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><fonts count="4"><font><sz val="10"/><name val="Calibri"/></font><font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font><font><b/><sz val="14"/><name val="Calibri"/></font><font><u/><color rgb="FF0563C1"/><sz val="10"/><name val="Calibri"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF2F4A6E"/></patternFill></fill></fills><borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border><border><left style="thin"><color rgb="FFBFBFBF"/></left><right style="thin"><color rgb="FFBFBFBF"/></right><top style="thin"><color rgb="FFBFBFBF"/></top><bottom style="thin"><color rgb="FFBFBFBF"/></bottom></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="5"><xf xfId="0"/><xf fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf><xf fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf><xf fontId="2" xfId="0" applyFont="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf><xf fontId="3" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>';
var sn=X(CFG.sheet).slice(0,31);
var wb='<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="'+sn+'" sheetId="1" r:id="rId1"/></sheets><definedNames><definedName name="_xlnm.Print_Titles" localSheetId="0">\''+sn+'\'!$2:$2</definedName></definedNames></workbook>';
var wbr='<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>';
var ct='<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>';
var rels='<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>';
var files=[{name:'[Content_Types].xml',data:SB(ct)},{name:'_rels/.rels',data:SB(rels)},{name:'xl/workbook.xml',data:SB(wb)},{name:'xl/_rels/workbook.xml.rels',data:SB(wbr)},{name:'xl/styles.xml',data:SB(styles)},{name:'xl/worksheets/sheet1.xml',data:SB(sheet)}];
if(srels){files.push({name:'xl/worksheets/_rels/sheet1.xml.rels',data:SB(srels)});}
return zip(files);}
function dl(){var d=CFG.data.filter(function(e){return cur==='all'||(cur==='q'&&e.q)||(cur==='ex'&&!e.q);});
var headers=[CFG.c_date,CFG.c_cat,CFG.c_event,CFG.c_detail,CFG.c_link];
var body=d.map(function(e){return [e.iso,e.q?CFG.catq:CFG.catgen,e.title,e.detail,e.link?{link:e.link}:''];});
var bytes=buildXlsx(headers,body);
var blob=new Blob([bytes],{type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'});
var suf=cur==='q'?'_qatar':(cur==='ex'?'_ex-qatar':'');
var a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=CFG.fname+suf+(CFG.date?'_'+CFG.date:'')+'.xlsx';document.body.appendChild(a);a.click();setTimeout(function(){URL.revokeObjectURL(a.href);a.remove();},1500);}
var b=document.getElementById('tldl');if(b)b.addEventListener('click',dl);
})();"""


# 일간/주간 모니터 엑셀(2시트)·워드 내보내기 — 페이지 DOM을 읽어 본사 보고용 문서 생성(순수 클라이언트·무료)
_MON_SCRIPT = r"""(function(){
var URLBASE='https://kotradoha.github.io/qatar-media-monitor/';
var I18={
ko:{s1:'이슈별 요약',s2:'기사 목록',cNo:'번호',cIssue:'이슈',cSum:'요약',cMedia:'매체',cArt:'기사 제목',cDt:'보도일시',wMedia:'발췌 매체',edD:'일간 제{n}호',edW:'주간 종합',lPer:'모니터링 기간',lUpd:'모니터링 일시',org:'주카타르대사관 Commercial Section · KOTRA 도하무역관',note:'본 자료는 카타르·이란·한국 등의 공개 언론 보도와 유관기관 자료를 Google·네이버 뉴스 및 알자지라·BBC 등 매체 RSS와 연구기관 도메인에서 카타르·중동·에너지 등 키워드로 자동 수집·요약한 참고용 결과입니다. 각 매체가 공개한 제목·요약(스니펫)을 근거로 하며, 유료 매체 전문은 원문 링크를 통해 직접 로그인·구독하셔야 열람하실 수 있습니다. 수집 기사는 Anthropic Claude(Sonnet 5)가 이슈별로 분류·요약하고 영어·아랍어로 번역하며, GitHub Actions로 하루 두 번(카타르 시각 07:00·15:30) 자동 게시됩니다. 자동 수집 특성상 일부가 누락될 수 있으니 중요한 이슈는 원문으로 재확인하시기 바랍니다.',gHead:'카타르 정부 동향',gDev:'정부 동향',gRep:'관련 보도',gGo:'바로가기',fname:'카타르_언론모니터링'},
en:{s1:'Issue summaries',s2:'Article list',cNo:'No.',cIssue:'Issue',cSum:'Summary',cMedia:'Outlet',cArt:'Article',cDt:'Published',wMedia:'Cited outlets',edD:'Daily No.{n}',edW:'Weekly review',lPer:'Coverage',lUpd:'Compiled',org:'Embassy of the ROK in Qatar, Commercial Section · KOTRA Doha',note:'This reference digest automatically collects and summarizes public media reporting and institutional materials from Qatar, Iran, Korea and other key countries, gathered from Google and Naver News, outlet RSS feeds (Al Jazeera, BBC, etc.) and research-institute domains using keywords such as Qatar, the Middle East and energy. It relies on the headlines and summary snippets each outlet publishes; the full text of paid outlets can only be viewed by logging in or subscribing directly via the original links. Collected articles are classified, summarized and translated into English and Arabic by Anthropic Claude (Sonnet 5), and published automatically twice a day (07:00 and 15:30 Qatar time) via GitHub Actions. As collection is automated, some items may be missing, so please re-verify important issues against the original sources.',gHead:'Qatar Government Developments',gDev:'Development',gRep:'Source',gGo:'Open',fname:'Qatar_Media_Monitor'},
ar:{s1:'ملخصات القضايا',s2:'قائمة المقالات',cNo:'الرقم',cIssue:'القضية',cSum:'الملخص',cMedia:'الوسيلة',cArt:'المقال',cDt:'تاريخ النشر',wMedia:'الوسائل',edD:'العدد اليومي {n}',edW:'المراجعة الأسبوعية',lPer:'فترة الرصد',lUpd:'وقت الرصد',org:'سفارة جمهورية كوريا لدى قطر · القسم التجاري · كوترا الدوحة',note:'هذا الموجز المرجعي يجمع ويلخّص تلقائيًا التقارير الإعلامية العامة ومواد الجهات المعنية من قطر وإيران وكوريا ودول رئيسية أخرى، مجمّعة من Google وNaver News وموجزات RSS للوسائل (الجزيرة، BBC، وغيرها) ونطاقات مراكز الأبحاث بكلمات مفتاحية مثل قطر والشرق الأوسط والطاقة. يستند إلى العناوين ومقتطفات الملخصات التي تنشرها كل وسيلة؛ ولا يمكن الاطلاع على النص الكامل للوسائل المدفوعة إلا بتسجيل الدخول أو الاشتراك مباشرةً عبر الروابط الأصلية. تُصنّف المقالات وتُلخّص وتُترجم إلى الإنجليزية والعربية بواسطة Anthropic Claude (Sonnet 5)، وتُنشر تلقائيًا مرتين يوميًا (07:00 و15:30 بتوقيت قطر) عبر GitHub Actions. ونظرًا لطبيعة الجمع الآلي قد تغيب بعض العناصر، لذا يُرجى إعادة التحقق من القضايا المهمة عبر المصادر الأصلية.',gHead:'التطورات الحكومية القطرية',gDev:'التطور',gRep:'المصدر',gGo:'فتح',fname:'rasd_iaalam_qatar'}};
var LANG=(document.documentElement.lang||'ko'); var T=I18[LANG]||I18.ko; var RTL=(LANG==='ar');
function txt(e){return e?(e.textContent||'').replace(/\s+/g,' ').trim():'';}
function scrape(){
  var title=txt(document.querySelector('h1'));
  var sm=document.querySelectorAll('.submeta > span');
  var updated=sm[0]?txt(sm[0]).replace(/^[^:：]*[:：]\s*/,''):'';
  var period=sm[1]?txt(sm[1]).replace(/^[^:：]*[:：]\s*/,''):'';
  // 회차번호(모니터링 일시에서 계산)
  var edn='';var m=updated.match(/(\d{4})\/(\d{1,2})\/(\d{1,2})[^0-9]*?(\d{1,2}):(\d{2})/);
  if(document.body.classList.contains('ed-weekly')){edn=T.edW;}
  else if(m){var y=+m[1],mo=+m[2],da=+m[3],hh=+m[4];var base=Date.UTC(2026,7,1);var cur=Date.UTC(y,mo-1,da);var days=Math.round((cur-base)/86400000);var no=days*2+(hh<12?1:2);if(no>=1)edn=T.edD.replace('{n}',no);}
  var issues=[];
  document.querySelectorAll('.issue').forEach(function(iss){
    var theme=txt(iss.querySelector('.ihead h2'))||txt(iss.querySelector('.ihead'));
    var sum=[];iss.querySelectorAll('.sumbul li').forEach(function(li){var t=txt(li);if(t)sum.push(t);});
    var arts=[],seen={};
    iss.querySelectorAll('a').forEach(function(a){var s=a.querySelector('.src');if(!s)return;
      var st=txt(s);var parts=st.split(' · ');var dt='',src=st;
      if(parts.length>=2 && /\d{1,2}\/\d{1,2}/.test(parts[parts.length-1])){dt=parts.pop().trim();src=parts.join(' · ').trim();}
      var at=txt(a).replace(st,'').trim();
      var key=src+'|'+at;if(seen[key])return;seen[key]=1;
      arts.push({src:src,art:at,dt:dt,url:a.getAttribute('href')||''});});
    if(theme)issues.push({theme:theme,sum:sum,arts:arts});
  });
  // 카타르 정부 동향(이슈 위 섹션) — 동향 문장 + 관련보도(매체·URL). 없으면 빈 배열.
  var gov=[];
  document.querySelectorAll('.govcard .govul li').forEach(function(li){
    var links=[];
    li.querySelectorAll('a.govlink').forEach(function(a){
      var nm=txt(a).replace(/^↗\s*/,'').trim();
      var u=a.getAttribute('href')||'';
      if(u)links.push({src:nm,url:u});
    });
    var clone=li.cloneNode(true);
    Array.prototype.forEach.call(clone.querySelectorAll('a.govlink'),function(a){a.parentNode.removeChild(a);});
    var t=txt(clone);
    if(t)gov.push({t:t,links:links});
  });
  return {title:title,updated:updated,period:period,edn:edn,issues:issues,gov:gov};
}
// ===== ZIP(무압축) =====
var crcT=(function(){var t=[];for(var n=0;n<256;n++){var c=n;for(var k=0;k<8;k++){c=(c&1)?(0xEDB88320^(c>>>1)):(c>>>1);}t[n]=c>>>0;}return t;})();
function crc32(b){var c=0xFFFFFFFF;for(var i=0;i<b.length;i++){c=crcT[(c^b[i])&0xFF]^(c>>>8);}return (c^0xFFFFFFFF)>>>0;}
function SB(s){return new TextEncoder().encode(s);}
function u16(n){return [n&0xFF,(n>>8)&0xFF];}function u32(n){return [n&0xFF,(n>>8)&0xFF,(n>>16)&0xFF,(n>>24)&0xFF];}
function zip(files){var parts=[],cen=[],off=0;
files.forEach(function(f){var nm=SB(f.name),crc=crc32(f.data),sz=f.data.length;
var lh=new Uint8Array([].concat(u32(0x04034b50),u16(20),u16(0),u16(0),u16(0),u16(0),u32(crc),u32(sz),u32(sz),u16(nm.length),u16(0)));
parts.push(lh,nm,f.data);
cen.push(new Uint8Array([].concat(u32(0x02014b50),u16(20),u16(20),u16(0),u16(0),u16(0),u16(0),u32(crc),u32(sz),u32(sz),u16(nm.length),u16(0),u16(0),u16(0),u16(0),u32(0),u32(off))),nm);
off+=lh.length+nm.length+f.data.length;});
var cstart=off,csz=0;cen.forEach(function(x){csz+=x.length;});
var end=new Uint8Array([].concat(u32(0x06054b50),u16(0),u16(0),u16(files.length),u16(files.length),u32(csz),u32(cstart),u16(0)));
var all=parts.concat(cen,[end]),tot=all.reduce(function(a,x){return a+x.length;},0),out=new Uint8Array(tot),p=0;
all.forEach(function(x){out.set(x,p);p+=x.length;});return out;}
function X(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}
function dl(bytes,mime,name){var blob=new Blob([bytes],{type:mime});var a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=name;document.body.appendChild(a);a.click();setTimeout(function(){URL.revokeObjectURL(a.href);a.remove();},1500);}
function fnbase(D){var m=D.updated.match(/(\d{4})[.\/]\s*(\d{1,2})[.\/]\s*(\d{1,2})/);var ds=m?(m[1]+('0'+m[2]).slice(-2)+('0'+m[3]).slice(-2)):'';var tm=D.updated.match(/(\d{1,2}):(\d{2})/);var slot=tm?('_'+('0'+tm[1]).slice(-2)+tm[2]):'';var ed=D.edn?('_'+D.edn.replace(/\s+/g,'')):'';return T.fname+ed+(ds?'_'+ds+slot:'');}
// ===== XLSX(다중 시트) =====
function colL(c){var s='';c++;while(c>0){var m=(c-1)%26;s=String.fromCharCode(65+m)+s;c=Math.floor((c-1)/26);}return s;}
function cel(r,c,v,st){return '<c r="'+colL(c)+r+'" t="inlineStr" s="'+st+'"><is><t xml:space="preserve">'+X(v)+'</t></is></c>';}
function celNum(r,c,v,st){return '<c r="'+colL(c)+r+'" s="'+st+'"><v>'+v+'</v></c>';}   // 실수치(연번) — 텍스트 아님(초록 삼각형 경고 제거)
function sheetXml(sh){
  var sd='',r=0,merges=[],lastCol=colL(sh.headers.length-1),hyper=[];
  (sh.pre||[]).forEach(function(row){r++;sd+='<row r="'+r+'"'+(row.ht?' ht="'+row.ht+'" customHeight="1"':'')+'>';row.cells.forEach(function(cc,i){sd+=cel(r,i,cc.v,cc.s);});sd+='</row>';merges.push('A'+r+':'+lastCol+r);});
  var hr=r+1;sd+='<row r="'+hr+'">';sh.headers.forEach(function(h,i){sd+=cel(hr,i,h,'1');});sd+='</row>';
  sh.rows.forEach(function(row){r=++hr;sd+='<row r="'+hr+'">';row.forEach(function(v,i){
    // 데스크톱 엑셀은 하이퍼링크 대상이 255자를 넘으면 '복구 필요'로 파일을 손상 처리 → 링크 제거.
    //   255자 이하만 관계형 하이퍼링크로 걸고, 초과분(긴 구글뉴스 URL 등)은 링크 없이 텍스트만 표시(안전).
    if(v&&typeof v==='object'&&v.link&&v.link.length<=255){hyper.push({ref:colL(i)+hr,url:v.link});sd+=cel(hr,i,v.text,'7');}
    else if(v&&typeof v==='object'&&v.link){sd+=cel(hr,i,v.text,'2');}
    else if(v&&typeof v==='object'&&v.num!=null){sd+=celNum(hr,i,v.num,'8');}                                 // 연번=실수치·가운데정렬
    else {sd+=cel(hr,i,v,'2');}
  });sd+='</row>';hr=r;});
  (sh.post||[]).forEach(function(row){hr++;sd+='<row r="'+hr+'">';row.cells.forEach(function(cc,i){sd+=cel(hr,i,cc.v,cc.s);});sd+='</row>';merges.push('A'+hr+':'+lastCol+hr);});
  var cols='<cols>';sh.widths.forEach(function(w,i){cols+='<col min="'+(i+1)+'" max="'+(i+1)+'" width="'+w+'" customWidth="1"/>';});cols+='</cols>';
  var hrow=(sh.pre?sh.pre.length:0)+1;
  var af=sh.filter?('<autoFilter ref="A'+hrow+':'+lastCol+hr+'"/>'):'';
  var mc=merges.length?('<mergeCells count="'+merges.length+'">'+merges.map(function(m){return '<mergeCell ref="'+m+'"/>';}).join('')+'</mergeCells>'):'';
  var frz='<pane ySplit="'+hrow+'" topLeftCell="A'+(hrow+1)+'" activePane="bottomLeft" state="frozen"/>';
  var hl='';sh._rels='';
  if(hyper.length){
    hl='<hyperlinks>'+hyper.map(function(h,k){return '<hyperlink ref="'+h.ref+'" r:id="rId'+(k+1)+'"/>';}).join('')+'</hyperlinks>';
    sh._rels='<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'+hyper.map(function(h,k){return '<Relationship Id="rId'+(k+1)+'" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="'+X(h.url)+'" TargetMode="External"/>';}).join('')+'</Relationships>';
  }
  return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'+(RTL?' ':'')+'><sheetPr><pageSetUpPr fitToPage="1"/></sheetPr><sheetViews><sheetView '+(RTL?'rightToLeft="1" ':'')+'workbookViewId="0">'+frz+'</sheetView></sheetViews><sheetFormatPr defaultRowHeight="15"/>'+cols+'<sheetData>'+sd+'</sheetData>'+af+mc+hl+'<pageMargins left="0.5" right="0.5" top="0.6" bottom="0.6" header="0.3" footer="0.3"/><pageSetup paperSize="9" orientation="portrait" fitToWidth="1" fitToHeight="0"/></worksheet>';
}
function buildXlsx(sheets){
  var styles='<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><fonts count="5"><font><sz val="10"/><name val="Calibri"/></font><font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font><font><b/><sz val="14"/><name val="Calibri"/></font><font><sz val="9"/><color rgb="FF7A7A7A"/><name val="Calibri"/></font><font><u/><sz val="10"/><color rgb="FF0563C1"/><name val="Calibri"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF2F4A6E"/></patternFill></fill></fills><borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border><border><left style="thin"><color rgb="FFBFBFBF"/></left><right style="thin"><color rgb="FFBFBFBF"/></right><top style="thin"><color rgb="FFBFBFBF"/></top><bottom style="thin"><color rgb="FFBFBFBF"/></bottom></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="9"><xf xfId="0"/><xf fontId="1" fillId="2" borderId="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf><xf fontId="0" borderId="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf><xf fontId="2" applyFont="1"/><xf fontId="3" applyFont="1" applyAlignment="1"><alignment wrapText="1"/></xf><xf fontId="2" applyFont="1" applyAlignment="1"><alignment horizontal="center" wrapText="1"/></xf><xf fontId="0" applyFont="1" applyAlignment="1"><alignment horizontal="center" wrapText="1"/></xf><xf fontId="4" borderId="1" applyFont="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf><xf fontId="0" borderId="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>';
  var sheetParts=[],wbSheets='',wbRels='',cts='',dn='';
  sheets.forEach(function(sh,i){var id=i+1;var nm=X(sh.name).slice(0,31);
    var _sx=sheetXml(sh);
    sheetParts.push({name:'xl/worksheets/sheet'+id+'.xml',data:SB(_sx)});
    if(sh._rels){sheetParts.push({name:'xl/worksheets/_rels/sheet'+id+'.xml.rels',data:SB(sh._rels)});}
    wbSheets+='<sheet name="'+nm+'" sheetId="'+id+'" r:id="rId'+id+'"/>';
    wbRels+='<Relationship Id="rId'+id+'" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet'+id+'.xml"/>';
    cts+='<Override PartName="/xl/worksheets/sheet'+id+'.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>';
    var hrow=(sh.pre?sh.pre.length:0)+1;dn+='<definedName name="_xlnm.Print_Titles" localSheetId="'+i+'">\''+nm+'\'!$'+hrow+':$'+hrow+'</definedName>';
  });
  var sid=sheets.length+1;
  var wb='<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'+wbSheets+'</sheets><definedNames>'+dn+'</definedNames></workbook>';
  var wbr='<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'+wbRels+'<Relationship Id="rId'+sid+'" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>';
  var ct='<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'+cts+'<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>';
  var rels='<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>';
  var files=[{name:'[Content_Types].xml',data:SB(ct)},{name:'_rels/.rels',data:SB(rels)},{name:'xl/workbook.xml',data:SB(wb)},{name:'xl/_rels/workbook.xml.rels',data:SB(wbr)},{name:'xl/styles.xml',data:SB(styles)}].concat(sheetParts);
  return zip(files);
}
function exportXlsx(){
  var D=scrape();
  var head=D.title+(D.edn?('  ['+D.edn+']'):'');
  var meta=T.lUpd+': '+D.updated+'    '+T.lPer+': '+D.period;
  // Sheet1: 이슈별 요약
  var s1rows=D.issues.map(function(e,i){return [{num:i+1}, e.theme, e.sum.map(function(b){return '• '+b;}).join('\n')];});
  var sheet1={name:T.s1,headers:[T.cNo,T.cIssue,T.cSum],rows:s1rows,widths:[6,42,80],
    pre:[{cells:[{v:head,s:'5'}],ht:24},{cells:[{v:meta,s:'6'}]},{cells:[{v:'',s:'0'}]}],
    post:[{cells:[{v:'',s:'0'}]},{cells:[{v:T.note,s:'4'}]},{cells:[{v:'- '+T.org+'   ·   '+URLBASE,s:'4'}]}]};
  // Sheet2: 기사 목록(정렬용, 기사 제목에 원문 하이퍼링크)
  var s2rows=[];D.issues.forEach(function(e){e.arts.forEach(function(a){s2rows.push([e.theme,a.src,(a.url?{link:a.url,text:a.art}:a.art),a.dt]);});});
  var head2=head+' — '+T.s2;   // 기사목록 시트에도 동일 제목(+‘—기사목록’)·모니터링 기간 헤드
  var sheet2={name:T.s2,headers:[T.cIssue,T.cMedia,T.cArt,T.cDt],rows:s2rows,widths:[34,18,54,16],filter:true,
    pre:[{cells:[{v:head2,s:'5'}],ht:24},{cells:[{v:meta,s:'6'}]},{cells:[{v:'',s:'0'}]}]};
  var sheets=[];
  // Sheet0: 카타르 정부 동향(있을 때만, 이슈 앞) — 동향 한 줄당 관련보도 링크를 각 행에 클릭 가능하게.
  if(D.gov&&D.gov.length){
    var g0=[];
    D.gov.forEach(function(e,gi){
      var ls=e.links||[];
      if(ls.length){ls.forEach(function(l,li){
        g0.push([ li===0?{num:gi+1}:'', li===0?e.t:'', (l.url?{link:l.url,text:(l.src||T.gGo)}:(l.src||'')) ]);
      });}
      else{g0.push([{num:gi+1}, e.t, '']);}
    });
    sheets.push({name:T.gHead,headers:[T.cNo,T.gDev,T.gRep],rows:g0,widths:[6,82,22],
      pre:[{cells:[{v:head+' — '+T.gHead,s:'5'}],ht:24},{cells:[{v:meta,s:'6'}]},{cells:[{v:'',s:'0'}]}]});
  }
  sheets.push(sheet1);sheets.push(sheet2);
  dl(buildXlsx(sheets),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',fnbase(D)+'.xlsx');
}
// ===== DOCX =====
function wp(text,opt){opt=opt||{};var B=opt.bul||0;var pPr='<w:pPr>'+(RTL?'<w:bidi/>':'')+(B?'<w:tabs><w:tab w:val="left" w:pos="'+B+'"/></w:tabs><w:ind w:left="'+B+'" w:hanging="'+B+'"/>':(opt.hang?'<w:ind w:left="'+opt.hang+'" w:hanging="'+opt.hang+'"/>':''))+(opt.align?'<w:jc w:val="'+opt.align+'"/>':'')+((opt.sb||opt.sa!=null||opt.line)?'<w:spacing '+(opt.sb?'w:before="'+opt.sb+'" ':'')+(opt.sa!=null?'w:after="'+opt.sa+'" ':'')+(opt.line?'w:line="'+opt.line+'" w:lineRule="auto" ':'')+'/>':'')+'</w:pPr>';
  var rPr='<w:rPr>'+(opt.b?'<w:b/>':'')+(opt.sz?'<w:sz w:val="'+opt.sz+'"/>':'')+(opt.color?'<w:color w:val="'+opt.color+'"/>':'')+(RTL?'<w:rtl/>':'')+'</w:rPr>';
  var runs=B?('<w:r>'+rPr+'<w:t xml:space="preserve">\u2022</w:t><w:tab/></w:r><w:r>'+rPr+'<w:t xml:space="preserve">'+X(text)+'</w:t></w:r>'):('<w:r>'+rPr+'<w:t xml:space="preserve">'+X(text)+'</w:t></w:r>');
  return '<w:p>'+pPr+runs+'</w:p>';}
function cellXml(w,paras){return '<w:tc><w:tcPr><w:tcW w:w="'+w+'" w:type="dxa"/><w:tcMar><w:top w:w="60" w:type="dxa"/><w:bottom w:w="60" w:type="dxa"/><w:left w:w="90" w:type="dxa"/><w:right w:w="90" w:type="dxa"/></w:tcMar></w:tcPr>'+(paras||'<w:p/>')+'</w:tc>';}
function exportDocx(){
  var D=scrape();var LW=7138,RW=2500;
  var body='';
  body+=wp(D.title,{b:true,sz:32,align:'center',sa:60});
  body+=wp((D.edn?D.edn+'   ':'')+T.lUpd+': '+D.updated+'   '+T.lPer+': '+D.period,{sz:18,color:'666666',align:'center',sa:160});
  // 카타르 정부 동향(이슈 앞) — 동향 문장 + 관련 매체명(괄호). 있을 때만.
  if(D.gov&&D.gov.length){
    body+=wp(T.gHead,{b:true,sz:24,sb:160,sa:60});
    D.gov.forEach(function(e){
      var srcs=(e.links||[]).map(function(l){return l.src;}).filter(Boolean).join(', ');
      body+=wp(e.t+(srcs?'  ('+srcs+')':''),{sz:19,sa:40,align:'both',bul:180});
    });
  }
  D.issues.forEach(function(e,i){
    body+=wp((i+1)+'. '+e.theme,{b:true,sz:24,sb:160,sa:60});
    // 워드 버전은 우측 '발췌 매체' 열을 제거하고 요약만 단일 열(전폭)로 표시(HTML은 2열 유지).
    body+=e.sum.map(function(b){return wp(b,{sz:19,sa:40,align:'both',bul:180});}).join('')||'<w:p/>';
  });
  body+=wp(T.note,{sz:16,color:'777777',sb:70,align:'both'});
  body+=wp('- '+T.org,{sz:16,color:'777777',sb:40,sa:0,line:240,align:'right'});
  body+=wp('('+URLBASE+')',{sz:16,color:'777777',sb:0,sa:0,line:240,align:'right'});
  var sect='<w:sectPr>'+(RTL?'<w:bidi/>':'')+'<w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>';
  var doc='<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'+body+sect+'</w:body></w:document>';
  var ct='<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>';
  var rels='<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>';
  dl(zip([{name:'[Content_Types].xml',data:SB(ct)},{name:'_rels/.rels',data:SB(rels)},{name:'word/document.xml',data:SB(doc)}]),'application/vnd.openxmlformats-officedocument.wordprocessingml.document',fnbase(D)+'.docx');
}
var bx=document.getElementById('dlxlsx');if(bx)bx.addEventListener('click',exportXlsx);
var bd=document.getElementById('dldocx');if(bd)bd.addEventListener('click',exportDocx);
})();"""


def render(items, win_label, issues, flat_text, issue_pool=None, archive_list=None,
           reports=None, edition=None, weekly_inline=None, lang="ko", nav=None, home_url=None, new_since=None,
           weekly_from=None, qatar_gov=None):
    L = LANG.get(lang, LANG["ko"])
    # 모니터링 기간 표기: 주간+일일 동시 발행일(weekly_from 있음)은 두 줄로 (주간)/(일일) 구분
    # (카타르시간) 표기는 볼드 밖 .tz로 분리
    _tzsuf = f" ({L['tz']})"
    _wl = win_label[:-len(_tzsuf)] if win_label.endswith(_tzsuf) else win_label
    window_tz = f' <span class="tz">({esc(L["tz"])})</span>' if win_label.endswith(_tzsuf) else ''
    if weekly_from:
        _wk = L["wk_range"]
        window_html = f'{esc(L["two_wk"])} {esc(_wk)}<br>{esc(L["two_dl"])} {esc(_wl)}'
    else:
        window_html = esc(_wl)
    home_url = home_url or SITE_BASE
    now_utc = datetime.now(timezone.utc)
    now_q = now_utc.astimezone(TZ)
    _wd = {"ko": ["월", "화", "수", "목", "금", "토", "일"],
           "en": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
           "ar": ["الإثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
           }.get(lang, ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])
    # 표시용 모니터링 일시. 특정 회차의 실제 실행이 늦어졌을 때 표기 시각만 정규 슬롯(예: 07:0X·15:3X)으로 보정하기 위한 1회성 override 지원.
    _ov = globals().get("UPDATED_TIME_OVERRIDE")
    _hhmm = _ov if _ov else now_q.strftime('%H:%M')
    updated_str = f"{now_q.year}. {now_q.month}. {now_q.day}.({_wd[now_q.weekday()]}) {_hhmm}"
    if issue_pool is None:
        issue_pool = items[:POOL_FOR_ISSUES]
    # 전체 기사 목록의 현지어(아랍/페르시아어) 정리 — 한국·영어판에 한함(아랍어판은 원문 전량 유지).
    #   이슈 요약과 동일 기준: 같은 사안을 영어·국내 매체가 이미 커버한 현지어 기사는 목록에서 제외,
    #   영어권이 다루지 않은 현지어 단독 사안만 남긴다. 목록에서 빠지면 상단 건수도 함께 줄어 일치가 유지된다.
    if lang != "ar" and issues:
        _keep_ll = _kept_local_links(issues, issue_pool)
        items = [x for x in items if _alang(x) not in ("ar", "fa") or x.get("link") in _keep_ll]
    # 전체 기사 목록 컬럼은 '출처 매체의 권역' 기준으로 분류(한국 매체가 카타르 현지 칸에 섞이지 않도록)
    # 전체 목록은 권역별 상한 없이 전량 노출 → 목록 총계가 상단 '모니터링 건수' 합계와 정확히 일치(4개 권역이 items를 빠짐없이 분할).
    qatar = [x for x in items if x["region"] == "qatar"]
    me_ir = [x for x in items if x["region"] == "iran"]
    me_ov = [x for x in items if x["region"] == "overseas"]
    me_kr = [x for x in items if x["region"] == "korea"]
    # 모니터링 건수: 카타르 관련(현지매체+카타르 키워드) vs 그 외 중동 정세 — 관련성 기준, 미제한 집계
    n_qatar = sum(1 for x in items if x["qatar"] or x["region"] == "qatar")
    n_mideast = len(items) - n_qatar

    def block(rows, empty):
        return "\n".join(li(x, now_utc, L, lang) for x in rows) or f'<li class="empty">{empty}</li>'

    # 일일 페이지는 항상 동일한 형식(요일 무관). 주간 발행일에도 주간 내용은 끼워넣지 않고 상단 CTA 버튼(weekly_inline)만 노출.
    _isweekly = (edition == "weekly")
    _dsep = ''
    # 주간 단독 페이지만 이슈 섹션 제목을 '지난주 언론동향'으로. 일일 페이지는 항상 '주요 이슈별 요약'.
    _dhead = L.get("sum_head_wk", L["sum_head"]) if _isweekly else L["sum_head"]
    # 카타르 정부 동향 박스 — 주간 단독 페이지는 '지난주 카타르 정부동향' 헤더 사용
    _gov = render_qatar_gov(qatar_gov, lang, weekly=_isweekly)
    if issues:
        summary_html = (_dsep + _gov + f'<div class="sumhead"><span class="bar"></span>{esc(_dhead)} '
                        f'<span class="ai">{esc(L["ai"])}</span></div>' + render_issues(issues, issue_pool, now_utc, L, collapse_links=(edition == "weekly"), lang=lang))
    elif flat_text:
        summary_html = (_dsep + _gov + f'<div class="card sum"><div class="sumhead"><span class="bar"></span>{esc(_dhead if _isweekly else L["sum_head_flat"])} '
                        f'<span class="ai">{esc(L["ai"])}</span></div>'
                        f'<div class="sumbody">{summary_to_html(flat_text)}</div></div>')
    else:
        diag = " · ".join(LLM_DIAG[-3:]) if LLM_DIAG else ""
        diag_html = f'<div class="pl" style="color:var(--muted);font-size:11px;margin-top:6px">{esc(L["diag"])}: {esc(diag)}</div>' if diag else ""
        summary_html = (_gov + f'<div class="card sum"><div class="sumhead"><span class="bar"></span>{esc(L["sum_head_flat"])}</div>'
                        f'<div class="sumbody"><div class="pl" style="color:var(--muted)">{esc(L["sum_none_body"])}</div>'
                        f'{diag_html}</div></div>')

    # 본사 보고용 엑셀·워드 다운로드 바(이슈가 있을 때만) — '이슈 요약'과 '전체 기사 목록' 사이
    if issues:
        dlbar = (f'<div class="dlbar"><span class="dll">{esc(L["dl_label"])}</span>'
                 f'<button class="dlbtn" id="dlxlsx">{esc(L["dl_xlsx"])}</button>'
                 f'<button class="dlbtn" id="dldocx">{esc(L["dl_docx"])}</button></div>')
        monscript = f'<script>{_MON_SCRIPT}</script>'
    else:
        dlbar = ""
        monscript = ""

    quick = ""
    for sec_title, group_names in QUICK_SECTIONS:
        sec_disp = sec_title if lang == "ko" else QSEC_I18N.get(sec_title, {}).get(lang, sec_title)
        quick += f'<div class="qsec">{esc(sec_disp)}</div>'
        for g in group_names:
            links = QUICK_LINKS.get(g, [])
            if not links:
                continue
            g_disp = g if lang == "ko" else QGROUP_I18N.get(g, {}).get(lang, g)
            slinks = sorted(links, key=_ql_key)   # 그룹 내 가나다/ABC 정렬(표기명은 고유명 유지)
            chips = "".join(f'<a href="{esc(u)}" target="_blank" rel="noopener">{esc(n)}</a>' for n, u in slinks)
            quick += f'<div class="qgroup"><div class="qh">{esc(g_disp)}</div><div class="qchips">{chips}</div></div>'

    # 분석·보고서 — main()에서 누적·정렬해 넘겨준 목록(최신순). 없으면 이번 창의 report 항목으로 폴백.
    rep_list = reports if reports is not None else [x for x in items if x.get("report")]
    # 한국·영어 페이지에는 아랍어 제목 보고서 제외(대부분 한국 독자가 아랍어에 익숙지 않음) — 아랍어 페이지에는 그대로 노출
    if lang != "ar":
        rep_list = [x for x in rep_list if not _mostly_arabic(x.get("title", ""))]
    def rep_dt(x):
        d = x.get("dt")
        return d.astimezone(TZ).strftime("%m/%d") if hasattr(d, "astimezone") else str(d or "")[:10]
    def rep_row(x):
        # '이번 회차 신규'는 발행일이 아니라 '이번 회차에 처음 목록에 들어온 시각(added)' 기준 —
        # 리스트는 누적되고, 당 회차 창(new_since) 이후 새로 유입된 항목만 뱃지 표시.
        # 국내/해외는 폴드로 이미 구분되므로 행별 지역 태그는 생략(중복 제거).
        _a = x.get("added") or x.get("dt")
        is_new = bool(new_since and hasattr(_a, "astimezone") and _a >= new_since)
        newb = f'<span class="newtag">{esc(L["rep_new"])}</span>' if is_new else ""
        return (f'<a href="{esc(_report_display_href(x))}" target="_blank" rel="noopener">'
                f'{newb}{esc(x["title"])}'
                f'<span class="src">({esc(x["source"])} · {rep_dt(x)})</span></a>')
    # 한국 / 해외 — 각각 별도 '열기' 폴드. 제목은 각 버튼 안에 넣고(별도 헤딩 없음), 누적분 전체를 표시(폴드 기본 접힘).
    ko_rep = [x for x in rep_list if x.get("region") == "korea"]
    ov_rep = [x for x in rep_list if x.get("region") != "korea"]
    _sfx = {"ko": ("한국", "해외"), "en": ("Korea", "Overseas"),
            "ar": ("كوريا", "دولي")}.get(lang, ("Korea", "Overseas"))
    def _rep_fold(suffix, xs):
        if not xs:
            return ""
        body = "".join(rep_row(x) for x in xs)     # 상한 없이 누적분 전부 노출
        return ('<details class="foldbox reportfold">'
                '<summary><span class="chev">▸</span>'
                f'{esc(L["rep_head"])} - {esc(suffix)}<span class="hnote">({len(xs)})</span>'
                f'<span class="exp exp-c">{esc(L["expand"])} ▾</span>'
                f'<span class="exp exp-o">{esc(L["collapse"])} ▴</span></summary>'
                f'<div class="reprows">{body}</div></details>')
    report_html = _rep_fold(_sfx[0], ko_rep) + _rep_fold(_sfx[1], ov_rep)

    # 지난 회차 콤보박스 — 해당 언어 아카이브(일간/주간 optgroup 구분, 최신순)
    opts_daily, opts_weekly = "", ""
    for kind, label, fname in (archive_list or []):
        o = f'<option value="{SITE_BASE}archive/{esc(fname)}">{esc(label)}</option>'
        if kind == "weekly":
            opts_weekly += o
        else:
            opts_daily += o
    # 일간·주간을 좌우 두 개의 별도 드롭다운으로 분리 — 각각 쌓여도 서로 안 묻히고 짧게 유지
    # 서버측 옵션은 무JS 폴백. 아래 스크립트가 매니페스트로 '전체 회차'를 동적 재구성(현재 보는 회차 selected).
    _albl = json.dumps({"latest": L["arch_latest"], "daily": L["arch_daily"], "weekly": L["arch_weekly"], "seld": L["sel_d"], "selw": L["sel_w"]}, ensure_ascii=False)
    _archscript = """<script>(function(){var LB=__LB__;var B="__BASE__";
var lang=document.documentElement.lang||"ko";
var cur=(location.pathname.split("/").pop()||"index.html");
fetch(B+"archive/manifest.json",{cache:"no-store"}).then(function(r){return r.json();}).then(function(m){
var sd=document.getElementById("archsel-d"),sw=document.getElementById("archsel-w");if(!m)return;
var home=(m.home&&m.home[lang])||B;var ld=(m.latest_daily&&m.latest_daily[lang])||"";
var xs=(m.issues||[]).filter(function(x){return x.lang===lang;});
xs.sort(function(a,b){return a.dt<b.dt?1:(a.dt>b.dt?-1:0);});
function e(t){return String(t).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");}
var d='<option value="">'+e(LB.seld)+'</option><option value="'+e(home)+'">'+e(LB.latest)+'</option>';var w='<option value="">'+e(LB.selw)+'</option>';
xs.forEach(function(x){if(x.kind!=="weekly"&&x.file===ld)return;
var sel=(x.file===cur?" selected":"");
var o='<option value="'+e(B+"archive/"+x.file)+'"'+sel+'>'+e(x.label)+'</option>';
if(x.kind==="weekly")w+=o;else d+=o;});
if(sd){sd.innerHTML=d;if(cur===ld||cur==="index.html"||cur===lang+".html"||cur===""){sd.selectedIndex=0;}}
if(sw){sw.innerHTML=w;}
}).catch(function(){});})();</script>""".replace("__LB__", _albl).replace("__BASE__", SITE_BASE)
    _dsel = (f'<select id="archsel-d" aria-label="{esc(L["arch_daily"])}" onchange="if(this.value)location.href=this.value">'
             f'<option value="">{esc(L["sel_d"])}</option><option value="{esc(home_url)}">{esc(L["arch_latest"])}</option>{opts_daily}</select>')
    _wsel = (f'<select id="archsel-w" aria-label="{esc(L["arch_weekly"])}" onchange="if(this.value)location.href=this.value">'
             f'<option value="">{esc(L["sel_w"])}</option>{opts_weekly}</select>')
    archive_html = (f'<div class="archsel"><span class="archlbl">{esc(L["arch_view"])}</span>'
                    f'{_dsel}{_wsel}'
                    f'<a class="archall" href="{esc(SITE_BASE)}archive/all.html">{esc(L.get("arch_all", "전체 회차"))} →</a>'
                    f'</div>' + _archscript)

    # 언어 전환 버튼
    nav = nav or {l: home_url for l in LANGS}
    navbtns = "".join(
        f'<a class="langbtn{" on" if l == lang else ""}" href="{esc(nav.get(l, home_url))}">{esc(LANG_NAME[l])}</a>'
        for l in LANGS)
    nav_html = (f'<div class="langrow">'
                f'<div class="lang">{navbtns}</div>'
                f'<a class="sitelink" href="{esc(FLIGHT_URL)}" target="_blank" rel="noopener">{esc(L["sister"])} →</a></div>')

    weekly_html = weekly_inline or ""

    # 주간 단독 페이지는 제목에서 '일간'을 빼고 '주간 언론 모니터링'만 표기
    _isw = (edition == "weekly")
    _title = L.get("title_wk", L["title"]) if _isw else L["title"]
    _title2 = (L.get("title2_wk", L.get("title2", "")) if _isw else L.get("title2", ""))
    return TEMPLATE.format(
        bodycls=("ed-weekly" if edition == "weekly" else ""),
        dir=L["dir"], htmllang=L["html"], nav=nav_html,
        archive=archive_html, report=report_html, weekly=weekly_html,
        ed_result=esc(L["ed_result_head"]),
        title=esc(_title), subtitle=esc(L["subtitle"]), scope=L["scope"],
        title2=(f'<div class="entitle">{esc(_title2)}</div>' if _title2 else ""),
        updated_label=esc(L["updated"]), tz=esc(L["tz"]), coverage_label=esc(L["coverage"]),
        counts=L["counts"].format(q=f"{n_qatar:,}", me=f"{n_mideast:,}"),
        counts_label=esc(L["counts_label"]),
        updated=updated_str, window=window_html, window_tz=window_tz,
        full_summary=esc(L["full_summary"].format(n=f"{len(qatar) + len(me_ov) + len(me_ir) + len(me_kr):,}")),
        full_note=esc(L["full_note"]),
        expand=esc(L["expand"]), collapse=esc(L["collapse"]),
        col_qatar=esc(L["col_qatar"]), col_iran=esc(L["col_iran"]), col_over=esc(L["col_over"]), col_korea=esc(L["col_korea"]),
        quick_head=esc(L["quick_head"]), quick_note=esc(L["quick_note"]),
        tlref=timeline_ref(lang),
        foot=esc(L["foot"]), sign=esc(L["sign"]),
        summary=summary_html,
        dlbar=dlbar, monscript=monscript,
        qatar=block(qatar, esc(L["empty_q"])),
        me_en=block(me_ov, esc(L["empty_over"])),
        me_ir=block(me_ir, esc(L["empty_iran"])),
        me_ko=block(me_kr, esc(L["empty_korea"])),
        quick=quick,
    )


TEMPLATE = """<!DOCTYPE html>
<html lang="{htmllang}" dir="{dir}">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<style>
  :root{{--bg:#0b1220;--panel:#131c2e;--panel2:#0f1729;--line:#243149;--txt:#e6edf7;--muted:#93a1b8;--accent:#4da3ff;--green:#2fbf71;--gold:#f2b134;--note-bg:#2a1615;--crit-text:#ff6b6a}}
  @media (prefers-color-scheme:light){{:root{{--bg:#f4f6fb;--panel:#fff;--panel2:#eef2f9;--line:#dbe2ee;--txt:#14213a;--muted:#5a6b85;--note-bg:#fbeceb;--crit-text:#b4211f}}}}
  *{{box-sizing:border-box}} body{{margin:0;background:var(--bg);color:var(--txt);line-height:1.5;
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Apple SD Gothic Neo","Malgun Gothic",sans-serif}}
  .wrap{{max-width:1180px;margin:0 auto;padding:6px 14px 60px}}
  header{{position:static;background:var(--bg);
    padding:4px 0 12px;border-bottom:1px solid var(--line);margin-bottom:16px;z-index:5}}
  .titrow{{display:flex;align-items:center;gap:9px;flex-wrap:wrap;
    position:sticky;top:0;z-index:50;background:var(--bg);border-bottom:1px solid var(--line);padding:7px 0 8px;margin-bottom:4px}}
  .titcol{{display:flex;flex-direction:column;gap:1px}}
  .entitle{{font-size:14px;font-weight:600;color:var(--muted);letter-spacing:-.01em;margin-top:2px}}
  .orgline{{font-size:12px;font-weight:600;color:var(--txt);margin-top:2px;letter-spacing:.2px}}
  .langrow{{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px}}
  .sitelink{{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;font-weight:700;color:var(--accent);
    text-decoration:none;border:1px solid var(--line);border-radius:8px;padding:4px 10px;background:var(--panel2);white-space:nowrap}}
  .sitelink:hover{{background:var(--panel);border-color:var(--accent)}}
  .lang{{display:grid;grid-template-columns:repeat(3,1fr);gap:4px;border:1px solid var(--line);border-radius:8px;padding:2px}}
  .langbtn{{position:relative;font-size:12.5px;font-weight:600;padding:5px 12px;border:none;border-radius:6px;background:transparent;color:var(--muted);text-decoration:none;white-space:nowrap;text-align:center;box-sizing:border-box}}
  .lang .langbtn:not(:first-child)::before{{content:"";position:absolute;inset-inline-start:-2px;top:25%;bottom:25%;width:1px;background:var(--line)}}
  .langbtn.on{{background:transparent;color:#fff}}.langbtn.on::after{{content:"";position:absolute;inset:3px;background:var(--accent);border-radius:6px;z-index:-1}}
  .langbtn:hover{{color:var(--txt)}}
  .langbtn.on:hover{{color:#fff}}
  .dot{{width:10px;height:10px;border-radius:50%;background:var(--green);animation:p 2s infinite}}
  @keyframes p{{0%{{box-shadow:0 0 0 0 rgba(47,191,113,.5)}}70%{{box-shadow:0 0 0 8px rgba(47,191,113,0)}}100%{{box-shadow:0 0 0 0 rgba(47,191,113,0)}}}}
  h1{{font-size:20px;font-weight:700;letter-spacing:-.01em;margin:0}}
  .sub{{color:var(--muted);font-size:13px;margin-top:4px;line-height:1.5}}
  .submeta{{color:var(--muted);font-size:14px;margin-top:10px;padding-top:10px;border-top:1px solid var(--line);display:flex;gap:6px 26px;flex-wrap:wrap}}
  .edresult{{text-align:center;font-size:15px;font-weight:800;color:var(--txt);margin:16px 0 4px;letter-spacing:.2px;word-break:keep-all}}
  .edresult .br{{color:var(--accent);font-weight:900;margin:0 6px}}
  .submeta .tz{{font-weight:400;color:var(--muted)}}
  .submeta img.emoji{{height:1.15em;width:1.15em;vertical-align:-0.18em;margin-inline-end:2px}}
  .submeta .cnt img.emoji{{filter:grayscale(.4) saturate(.6)}}
  .sub b,.submeta b{{color:var(--txt)}}
  .sumhead{{display:flex;align-items:center;gap:8px;font-size:15px;font-weight:800;margin:6px 0 12px;flex-wrap:wrap;word-break:keep-all}}
  .sumhead .bar{{width:3px;height:16px;background:var(--accent);border-radius:2px}}
  .ai{{font-size:10.5px;font-weight:700;color:var(--accent);background:transparent;border:1px solid var(--accent);padding:1px 7px;border-radius:6px;white-space:nowrap}}
  .issue{{background:var(--panel);border:1px solid var(--line);border-radius:14px;margin-bottom:12px;overflow:hidden}}
  .issue .ihead{{display:flex;align-items:baseline;gap:8px;padding:11px 15px;border-bottom:1px solid var(--line);background:var(--panel2)}}
  .issue .ihead .num{{flex:0 0 auto;font-size:11.5px;font-weight:800;color:#111;background:var(--gold);border-radius:6px;padding:1px 8px}}
  .issue .ihead h2{{font-size:14.5px;margin:0;line-height:1.5}}
  .row{{display:grid;grid-template-columns:0.78fr 1.22fr;gap:0}}
  .row.solo{{grid-template-columns:1fr}}
  @media (max-width:760px){{.row{{grid-template-columns:1fr}}}}
  .left{{padding:13px 16px;border-inline-end:1px solid var(--line)}}
  @media (max-width:760px){{.left{{border-inline-end:none;border-bottom:1px solid var(--line)}}}}
  .left .sh{{font-size:11px;color:var(--accent);font-weight:800;text-transform:uppercase;letter-spacing:.4px;margin-bottom:6px}}
  .left p{{margin:0 0 8px;font-size:13.5px}}
  .left .sumbul{{list-style:disc;margin:0;padding-inline-start:18px}}
  .left .sumbul li{{font-size:13.5px;line-height:1.55;margin:0 0 8px;padding:0;border:none}}
  .left .sumbul li:last-child{{margin-bottom:0}}
  .left .qimpact{{background:var(--note-bg);border:1px solid var(--gold);border-radius:10px;padding:9px 11px;margin:0 0 11px}}
  .left .qimpact .qh{{font-size:11.5px;font-weight:800;color:var(--crit-text);letter-spacing:.3px;margin-bottom:5px}}
  .left .qbul{{list-style:disc;margin:0;padding-inline-start:18px}}
  .left .qbul li{{font-size:13px;line-height:1.5;margin:0 0 6px;color:var(--txt)}}
  .left .qbul li:last-child{{margin-bottom:0}}
  .left .qimpact .qlinks{{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}}
  .left .qimpact .qlink{{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;font-weight:700;color:var(--crit-text);border:1px solid var(--gold);border-radius:6px;padding:2px 8px;text-decoration:none;background:transparent}}
  .left .qimpact .qlink .ic{{font-weight:800}}
  .left .qimpact .qlink:hover{{background:var(--gold);color:#1a1a1a}}
  .right{{padding:13px 16px}}
  .grp{{margin-bottom:9px}} .grp .gh{{font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.4px;margin-bottom:4px}}
  .grp a{{display:block;color:var(--txt);text-decoration:none;font-size:13px;font-weight:600;margin:5px 0}}
  .grp a:hover{{color:var(--accent);text-decoration:underline}}
  .grp a .src{{display:block;color:var(--muted);font-size:11px;font-weight:400;margin-top:1px}}
  .linkfold{{border-top:1px solid var(--line)}}
  .linkfold>summary{{list-style:none;cursor:pointer;padding:9px 16px;font-size:12.5px;font-weight:700;color:var(--accent);user-select:none;display:flex;align-items:center;gap:6px}}
  .linkfold>summary::-webkit-details-marker{{display:none}}
  .linkfold>summary::before{{content:"▸";font-size:11px;transition:transform .15s}}
  .linkfold[open]>summary::before{{content:"▾"}}
  .linkfold>summary:hover{{text-decoration:underline}}
  .foldwrap{{padding:2px 16px 12px;display:flex;flex-wrap:wrap;gap:0 26px}}
  .foldwrap .grp{{flex:1 1 240px;min-width:220px}}
  .tq{{font-size:10px;font-weight:700;color:#111;background:var(--gold);border-radius:5px;padding:0 5px;margin-inline-end:4px;vertical-align:middle}}
  .card{{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:14px 15px;margin-bottom:14px}}
  .card.sum{{background:linear-gradient(180deg,rgba(77,163,255,.08),transparent),var(--panel)}}
  .sumbody .sh{{font-weight:800;margin:11px 0 4px;font-size:13px;color:var(--accent)}}
  .sumbody .bl{{position:relative;padding-left:14px;margin:4px 0;font-size:13.5px}}
  .sumbody .bl:before{{content:"•";position:absolute;left:2px;color:var(--accent)}}
  .sumbody .pl{{font-size:13.5px;margin:3px 0}}
  .card h2{{font-size:14px;margin:0 0 10px;display:flex;align-items:center;gap:8px}}
  .card h2 .bar{{width:3px;height:15px;background:var(--accent);border-radius:2px}}
  .card.pin h2 .bar{{background:var(--gold)}}
  .grid{{display:grid;grid-template-columns:1fr 1fr;gap:14px}}
  @media (max-width:720px){{.grid{{grid-template-columns:1fr}}}}
  .grid3{{display:grid;grid-template-columns:1fr 1fr 1fr;gap:14px}}
  @media (max-width:820px){{.grid3{{grid-template-columns:1fr}}}}
  .grid4{{display:grid;grid-template-columns:1fr 1fr 1fr 1fr;gap:14px}}
  @media (max-width:980px){{.grid4{{grid-template-columns:1fr 1fr}}}}
  @media (max-width:560px){{.grid4{{grid-template-columns:1fr}}}}
  img.emoji{{height:1em;width:1em;margin:0 .06em 0 .05em;vertical-align:-0.12em}}
  /* 접이식 박스(전체목록·보고서·바로가기) — 동일한 회색 스타일·기본 접힘 */
  details.foldbox{{margin:14px 0}}
  details.reportfold{{margin-top:8px}}
  .foldbox>summary{{cursor:pointer;list-style:none;user-select:none;display:flex;align-items:center;gap:8px;flex-wrap:wrap;
    font-size:14px;font-weight:800;color:var(--txt);letter-spacing:.2px;
    padding:13px 16px;border:1px solid var(--line);border-radius:12px;
    background:var(--panel2);transition:background .15s,box-shadow .15s}}
  .foldbox>summary::-webkit-details-marker{{display:none}}
  .foldbox>summary:hover{{background:var(--panel);box-shadow:0 0 0 3px rgba(127,127,127,.12)}}
  .foldbox[open]>summary{{margin-bottom:12px}}
  .foldbox .chev{{display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;
    border-radius:50%;background:var(--muted);color:#fff;font-size:12px;transition:transform .15s;flex:0 0 auto}}
  .foldbox[open] .chev{{transform:rotate(90deg)}}
  .foldbox .hnote{{font-weight:400}}
  summary .exp{{margin-inline-start:auto;font-size:11.5px;font-weight:700;color:#fff;
    background:var(--muted);border-radius:7px;padding:3px 10px;white-space:nowrap}}
  summary .exp-o{{display:none;background:var(--panel2);color:var(--muted);border:1px solid var(--line)}}
  details[open]>summary .exp-c{{display:none}}
  details[open]>summary .exp-o{{display:inline-block}}
  /* ── 중동 전쟁 타임라인 버튼(상단, 작게, 새 탭 링크) ── */
  .tlbtnrow{{display:flex;justify-content:center;margin:4px 0 2px}}
  .tlbtn{{display:inline-flex;align-items:center;gap:7px;max-width:100%;padding:7px 13px;
    border:1px solid var(--line);border-radius:999px;background:var(--panel2);
    text-decoration:none;color:var(--muted);font-weight:700;font-size:12px;
    transition:background .15s,box-shadow .15s,color .15s}}
  .tlbtn:hover{{background:var(--panel);color:var(--txt);box-shadow:0 0 0 3px rgba(127,127,127,.1)}}
  .tlbtn-tag{{font-size:10px;font-weight:800;color:#fff;background:var(--accent);border-radius:5px;padding:1px 6px;white-space:nowrap;flex:0 0 auto}}
  .tlbtn-t{{word-break:keep-all;line-height:1.3}}
  .tlbtn-arr{{flex:0 0 auto;font-weight:700}}
  /* ── 카타르 정부 동향 섹션(제목=sumhead, 내용=흰색 이슈형 박스) ── */
  .govcard{{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:12px 15px;margin:0 0 12px}}
  .govul{{margin:0;padding-inline-start:18px;list-style:disc}}
  .govul li{{font-size:13px;line-height:1.6;margin:3px 0;color:var(--txt)}}
  .govlink{{display:inline-block;font-size:10.5px;font-weight:700;color:var(--accent);text-decoration:none;
    border:1px solid var(--line);border-radius:6px;padding:0 6px;margin-inline-start:5px;white-space:nowrap;vertical-align:baseline}}
  .govlink:hover{{background:var(--panel2)}}
  .govnone{{font-size:12.5px;color:var(--muted)}}
  .foldbox>.reprows,.foldbox>.qbody{{padding:0 2px}}
  ul{{list-style:none;margin:0;padding:0}}
  li{{padding:10px 0;border-bottom:1px solid var(--line)}} li:last-child{{border-bottom:none}}
  li a{{color:var(--txt);text-decoration:none;font-size:14px;font-weight:600}}
  li a:hover{{color:var(--accent);text-decoration:underline}}
  .dsc{{color:var(--muted);font-size:12.5px;margin-top:3px}}
  .meta{{color:var(--muted);font-size:11px;margin-top:3px;opacity:.8}}
  .empty{{color:var(--muted);font-size:13px}}
  .sechd{{font-size:13px;font-weight:800;color:var(--muted);margin:20px 0 8px;text-transform:uppercase;letter-spacing:.5px}}
  .qsec{{font-size:13.5px;font-weight:800;color:var(--txt);margin:18px 0 10px;padding-bottom:5px;border-bottom:1px solid var(--line)}}
  .qsec:first-child{{margin-top:2px}}
  .qgroup{{margin:2px 0 12px}} .qh{{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.4px;margin-bottom:6px}}
  .qchips{{display:flex;flex-wrap:wrap;gap:7px}}
  .qchips a{{font-size:12.5px;color:var(--accent);text-decoration:none;border:1px solid var(--line);background:var(--panel2);border-radius:8px;padding:5px 10px}}
  .qchips a:hover{{text-decoration:underline}}
  .archsel{{display:flex;align-items:center;gap:6px 8px;font-size:12.5px;color:var(--muted);margin:2px 0 12px;flex-wrap:wrap}}
  .archlbl{{flex:0 0 auto;white-space:nowrap}}
  .archall{{flex:0 0 auto;white-space:nowrap;color:var(--muted);text-decoration:none}}
  .archall:hover{{text-decoration:underline}}
  .archsel select{{font-size:12.5px;color:var(--txt);background:var(--panel2);border:1px solid var(--line);
    border-radius:8px;padding:5px 9px;flex:0 1 160px;min-width:0;max-width:none;
    text-overflow:ellipsis;white-space:nowrap;overflow:hidden}}
  .issno{{font-size:11.5px;font-weight:800;color:#111;background:var(--gold);border-radius:6px;padding:2px 9px}}
  h1 .edtag{{font-size:13px;font-weight:700;color:#111;background:var(--gold);border-radius:6px;padding:1px 8px;vertical-align:middle;letter-spacing:0}}
  .scopebar{{font-size:12.5px;color:var(--muted);background:linear-gradient(180deg,rgba(77,163,255,.07),transparent),var(--panel2);
    border:1px solid var(--line);border-radius:10px;padding:10px 13px;margin:2px 0 14px;line-height:1.55}}
  .scopebar b{{color:var(--txt);font-weight:700}}
  .tldiv{{display:block;border-top:1px dashed var(--line);margin:9px 0 8px}}
  .tlref{{display:block;font-size:12.5px;color:var(--muted)}}
  .tlref a{{color:var(--accent);font-weight:600;text-decoration:underline;text-underline-offset:3px;text-decoration-color:rgba(77,163,255,.45)}}
  .tlref a:hover{{text-decoration-color:var(--accent)}}
  /* 참고 링크 — 밑줄 텍스트 링크(버튼형 대신 면적 최소화) */
  .tlref a.tlchip,.tlchip{{display:inline;margin:0 12px 0 0;padding:0;border:0;background:none;border-radius:0;
    color:var(--accent);font-size:12.5px;font-weight:600;text-decoration:underline;
    text-underline-offset:3px;text-decoration-color:rgba(77,163,255,.45);white-space:nowrap}}
  .tlref a.tlchip:hover,.tlchip:hover{{background:none;text-decoration:underline;text-decoration-color:var(--accent)}}
  .tlref a.tlchip .arr,.tlchip .arr{{color:var(--accent);font-weight:700}}
  @media (max-width:560px){{
    .tlref a.tlchip,.tlchip{{display:inline;width:auto;margin:0 12px 0 0;padding:0;font-size:12.5px;white-space:normal}}
  }}
  .dlbar{{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin:2px 0 20px}}
  .dll{{font-size:12px;font-weight:700;color:var(--muted)}}
  .dlbtn{{font:inherit;font-size:12.5px;font-weight:700;color:var(--accent);background:var(--panel2);border:1px solid var(--line);border-radius:9px;padding:7px 14px;cursor:pointer;white-space:nowrap}}
  .dlbtn:hover{{border-color:var(--accent)}}
  @media print{{.dlbar{{display:none}}}}
  .tlref img.emoji{{height:1em;width:1em;vertical-align:-0.12em}}
  .wsec{{margin:2px 0 18px;padding:12px 15px 14px;border:1px solid rgba(77,163,255,.5);border-radius:14px;
    background:linear-gradient(180deg,rgba(77,163,255,.08),transparent)}}
  .wsec .sumhead{{margin-top:2px}}
  .wsec .issue .ihead .num{{background:var(--accent);color:#fff}}
  body.ed-weekly .issue .ihead .num{{background:var(--accent);color:#fff}}
  .wsec .wmeta{{font-size:11.5px;color:var(--muted);font-weight:400;margin-inline-start:auto}}
  .wsec .wlink{{margin-top:8px;font-size:12.5px}}
  .wsec .wlink a{{color:var(--accent);text-decoration:none}}
  .wsec .wlink a:hover{{text-decoration:underline}}
  a.wk-chip{{display:inline-block;vertical-align:middle;margin-inline-start:10px;padding:4px 13px;
    border:1px solid var(--crit-text);border-radius:999px;font-size:12.5px;font-weight:700;
    background:var(--panel);color:var(--crit-text);text-decoration:none;white-space:nowrap;
    transition:background .15s,color .15s}}
  a.wk-chip:hover{{background:var(--crit-text);color:var(--panel)}}
  .card.report{{border-color:rgba(242,177,52,.5);background:linear-gradient(180deg,rgba(242,177,52,.08),transparent)}}
  .rephead{{margin:20px 0 8px;font-size:15px;font-weight:800;color:var(--txt)}}
  .rephead .hnote{{font-size:12px;font-weight:400;color:var(--muted);margin-inline-start:6px}}
  .reprows a{{display:block;color:var(--txt);text-decoration:none;font-size:13.5px;font-weight:700;margin:7px 0}}
  .reprows a:hover{{color:var(--accent);text-decoration:underline}}
  .reprows a .src{{display:block;color:var(--muted);font-size:11px;font-weight:400;margin-top:1px}}
  .reprows a .tag{{display:inline-block;font-size:10px;font-weight:800;color:#111;background:var(--gold);border:1px solid transparent;border-radius:5px;padding:0 6px;margin-inline-end:6px;vertical-align:middle}}
  .reprows a .tag.tag-overseas{{background:transparent;color:var(--txt);border-color:var(--gold)}}
  .reprows a .newtag{{display:inline-block;font-size:10px;font-weight:800;color:#fff;background:#e5484d;border-radius:5px;padding:0 6px;margin-inline-end:6px;vertical-align:middle}}
  footer{{margin-top:22px;padding-top:14px;border-top:1px solid var(--line);color:var(--muted);font-size:12px;line-height:1.7}}
  footer .notice-emph{{margin-top:12px;padding:12px 14px;border-radius:10px;background:#e2eefb;border:1px solid rgba(42,120,214,0.35);color:#16305e;font-weight:600;font-size:12.5px;line-height:1.6}}
  footer .notice-sign{{text-align:end;margin-top:10px;font-weight:400;font-size:12px;color:#16305e;opacity:.9}}
  .hnote{{font-size:11px;font-weight:400;color:var(--muted);letter-spacing:0}}
  @media (max-width:520px){{h1{{font-size:16.5px}} .qchips a{{padding:6px 11px}}
    .archsel{{flex-wrap:nowrap;gap:6px}} .archlbl{{font-size:11.5px}}
    .archsel select{{flex:1 1 0;max-width:none;font-size:11.5px;padding:5px 7px}}
    .langrow{{justify-content:space-between;flex-wrap:nowrap;gap:8px}} .lang{{flex:0 1 auto;min-width:0;gap:6px}} .langbtn{{min-width:0;text-align:center;padding:10px 8px;font-size:14px}} .sitelink{{flex:0 0 auto}}
    .submeta > span{{flex-basis:100%}}}}
  /* 인쇄·PDF 저장(A4) — 밝은 배경·상호작용 요소 숨김·페이지 잘림 방지 */
  @media print {{
    :root{{--bg:#fff;--panel:#fff;--panel2:#fbfbfd;--line:#d0d0d0;--txt:#000;--muted:#555;--accent:#1e6bd6;--gold:#b8860b;--green:#2fbf71;--note-bg:#fbeceb;--crit-text:#b4211f}}
    @page{{size:A4;margin:12mm}}
    html,body{{background:#fff;color:#000}}
    .wrap{{max-width:none;margin:0;padding:0}}
    header{{position:static;border-bottom:1px solid #ccc}}
    .langbar,.archsel,.exp,.dot{{display:none !important}}
    a{{color:#000 !important;text-decoration:none}}
    .grid4{{grid-template-columns:1fr 1fr}}
    .issue,.card,details,.grp,.reprows a,li,.qgroup{{break-inside:avoid}}
    .issue,.card{{box-shadow:none}}
    h1{{font-size:16px}}
    .scopebar,.card.report{{background:#fff !important}}
  }}
</style>
</head>
<body class="{bodycls}">
<div class="wrap">
  {nav}
  <div class="titrow"><div class="titcol"><h1>{title}</h1>{title2}</div></div>
  <header>
    <div class="sub"><span>{subtitle}</span></div>
    <div class="scopebar">🎯 {scope}{tlref}</div>
    {archive}
    <div class="edresult"><span class="br">〈</span>{ed_result}<span class="br">〉</span>{weekly}</div>
    <div class="submeta">
      <span>🕒 {updated_label}: <b>{updated}</b> <span class="tz">({tz})</span></span>
      <span>🗓️ {coverage_label}: <b>{window}</b>{window_tz}</span>
      <span class="cnt">📊 {counts_label}: {counts}</span>
    </div>
  </header>

  {summary}

  {dlbar}

  <details class="fulllist foldbox">
    <summary><span class="chev">▸</span> {full_summary} <span class="hnote">{full_note}</span> <span class="exp exp-c">{expand} ▾</span><span class="exp exp-o">{collapse} ▴</span></summary>
    <div class="grid4">
      <div class="card"><h2><span class="bar"></span>{col_qatar}</h2><ul>{qatar}</ul></div>
      <div class="card"><h2><span class="bar"></span>{col_iran}</h2><ul>{me_ir}</ul></div>
      <div class="card"><h2><span class="bar"></span>{col_over}</h2><ul>{me_en}</ul></div>
      <div class="card"><h2><span class="bar"></span>{col_korea}</h2><ul>{me_ko}</ul></div>
    </div>
  </details>

  {report}

  <details class="foldbox">
    <summary><span class="chev">▸</span> {quick_head} <span class="hnote">{quick_note}</span> <span class="exp exp-c">{expand} ▾</span><span class="exp exp-o">{collapse} ▴</span></summary>
    <div class="qbody">{quick}</div>
  </details>

  <footer>
    <div class="notice-emph">{foot}<div class="notice-sign">{sign}</div></div>
  </footer>
</div>
{monscript}
<script src="https://cdn.jsdelivr.net/npm/twemoji@14.0.2/dist/twemoji.min.js" crossorigin="anonymous"></script>
<script>
  // 국기 이모지가 윈도우 등에서 'QA/IR/KR' 글자로 보이는 문제 방지 → 실제 국기 이미지로 렌더
  (function () {{
    function run() {{
      try {{
        if (window.twemoji) twemoji.parse(document.body, {{
          base: 'https://cdn.jsdelivr.net/gh/twitter/twemoji@14.0.2/assets/',
          folder: 'svg', ext: '.svg'
        }});
      }} catch (e) {{}}
    }}
    run();
    window.addEventListener('DOMContentLoaded', run);
  }})();
  // 인쇄·PDF 저장 시 접힌 섹션(전체 목록·보고서)을 자동으로 펼쳐 전부 출력, 인쇄 후 원복
  (function () {{
    var saved = [];
    window.addEventListener('beforeprint', function () {{
      saved = [];
      document.querySelectorAll('details').forEach(function (d) {{ saved.push([d, d.open]); d.open = true; }});
    }});
    window.addEventListener('afterprint', function () {{
      saved.forEach(function (p) {{ p[0].open = p[1]; }});
      saved = [];
    }});
  }})();
</script>
<img src="https://hits.sh/kotradoha.github.io/qatar-media-monitor.svg" alt="" aria-hidden="true" loading="eager" referrerpolicy="no-referrer-when-downgrade" style="position:absolute;left:0;top:0;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0);opacity:0;pointer-events:none">
</body>
</html>
"""

# 타임라인 독립 페이지(새 탭으로 열림) — 자체 완결형 스타일
TIMELINE_PAGE = """<!DOCTYPE html>
<html lang="{htmllang}" dir="{dir}">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<style>
  :root{{--bg:#0b1220;--panel:#131c2e;--panel2:#0f1729;--line:#243149;--txt:#e6edf7;--muted:#93a1b8;--accent:#6b7280;--gold:#f2b134;--qmaroon:#8A1538}}
  @media (prefers-color-scheme:light){{:root{{--bg:#f4f6fb;--panel:#fff;--panel2:#eef2f9;--line:#dbe2ee;--txt:#14213a;--muted:#5a6b85;--accent:#4b5563}}}}
  *{{box-sizing:border-box}}
  body{{margin:0;background:var(--bg);color:var(--txt);
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Noto Sans KR","Malgun Gothic",sans-serif;
    -webkit-text-size-adjust:100%}}
  img.emoji{{height:1em;width:1em;margin:0 .05em;vertical-align:-0.12em}}
  .wrap{{max-width:920px;margin:0 auto;padding:18px 16px 60px}}
  .tlback{{display:inline-block;font-size:12.5px;font-weight:700;color:#4da3ff;text-decoration:none;margin-bottom:8px}}
  .tlback:hover{{text-decoration:underline}}
  .tlpage-div{{border:0;border-top:2px solid var(--line);margin:6px 0 14px}}
  .tlpage-h{{display:flex;align-items:center;gap:9px;flex-wrap:wrap;margin:0 0 8px;font-size:20px;font-weight:800;line-height:1.3;word-break:keep-all}}
  .tlpage-tag{{font-size:12px;font-weight:800;color:#fff;background:#64748b;border-radius:7px;padding:2px 9px;white-space:nowrap}}
  .tlnotehead{{font-size:12px;color:var(--muted);line-height:1.55;margin:0 2px 20px}}
  .tlwrap{{position:relative}}
  .tlwrap::before{{content:"";position:absolute;inset-inline-start:99px;top:6px;bottom:8px;width:2px;background:var(--line)}}
  .tlrow{{position:relative;display:grid;grid-template-columns:88px 1fr;gap:0 22px;padding:0 0 18px}}
  .tlrow:last-child{{padding-bottom:2px}}
  .tldate{{text-align:end;line-height:1.25}}
  .tldate .tly{{display:block;font-size:11px;color:var(--muted);font-weight:700}}
  .tldate .tlmd{{display:block;font-size:13px;font-weight:800;color:var(--txt);white-space:nowrap}}
  .tldot{{position:absolute;inset-inline-start:94px;top:4px;width:11px;height:11px;border-radius:50%;
    background:#6b7280;border:2px solid var(--bg);z-index:1}}
  .tlbody{{display:flex;flex-direction:column;gap:11px;font-size:13.5px;line-height:1.6;color:var(--txt);word-break:keep-all}}
  .tlitem{{display:flex;align-items:flex-start;gap:10px}}
  .tltext{{flex:1 1 auto}}
  .tlitem.q .tltext{{font-weight:600}}
  .tllink{{flex:none;margin-top:1px;font-size:14px;line-height:1.3;text-decoration:none;color:var(--muted);
    border:1px solid var(--line);border-radius:6px;padding:0 6px;transition:color .12s,border-color .12s}}
  .tllink:hover{{color:var(--gold);border-color:var(--gold)}}
  .tlnote{{color:var(--muted);font-weight:400}}
  .tlq{{display:inline-block;font-size:10px;font-weight:800;color:#fff;background:var(--qmaroon);
    border-radius:5px;padding:0 6px;margin-inline-start:6px;margin-inline-end:6px;vertical-align:middle;white-space:nowrap}}
  .tlsrc{{margin-top:22px;padding-top:12px;border-top:1px solid var(--line);
    font-size:10.5px;color:var(--muted);line-height:1.7}}
  .tlsrc-l{{font-weight:800}}
  .tlpending{{margin-top:20px;border:1px dashed var(--accent);border-radius:10px;padding:8px 12px;background:var(--panel2)}}
  .tlpending>summary{{cursor:pointer;font-weight:800;font-size:13px;color:var(--accent)}}
  .tlpending ul{{margin:8px 0 0;padding-inline-start:18px}}
  .tlpending li{{font-size:12.5px;margin:5px 0;line-height:1.5}}
  .tlpending .cbadge{{display:inline-block;font-size:10.5px;color:var(--muted);border:1px solid var(--line);border-radius:6px;padding:0 5px;margin-inline-start:4px}}
  .tlpending a{{color:var(--muted);text-decoration:none;border-bottom:1px dotted var(--line);margin-inline-start:5px}}
  .tlpending a:hover{{color:var(--accent)}}
  .tlpending .pnote{{font-size:11px;color:var(--muted);margin-top:8px}}
  .tlsrc a{{color:var(--muted);text-decoration:none;border-bottom:1px dotted var(--line)}}
  .tlsrc a:hover{{color:var(--accent)}}
  .tlsrc-n{{margin-top:5px;font-size:10px;opacity:.85}}
  .tlbar{{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin:2px 0 16px}}
  .tlfilters{{display:inline-flex;border:1px solid var(--line);border-radius:9px;overflow:hidden}}
  .tlfbtn{{font:inherit;font-size:12px;font-weight:700;padding:6px 12px;border:0;background:transparent;color:var(--muted);cursor:pointer;border-inline-start:1px solid var(--line)}}
  .tlfbtn:first-child{{border-inline-start:0}}
  .tlfbtn.on{{background:#cbd5e1;color:#334155}}
  .tldlbtn{{font:inherit;font-size:12px;font-weight:700;color:var(--accent);background:var(--panel2);border:1px solid var(--line);border-radius:9px;padding:6px 12px;cursor:pointer;margin-inline-start:auto;white-space:nowrap}}
  .tldlbtn:hover{{border-color:var(--accent)}}
  @media (max-width:560px){{
    .tlwrap::before{{inset-inline-start:64px}}
    .tlrow{{grid-template-columns:54px 1fr;gap:0 16px}}
    .tldate .tlmd{{font-size:12px}}
    .tldot{{inset-inline-start:59px}}
    .tlpage-h{{font-size:17px}}
  }}
  /* A4 인쇄 최적화 */
  @media print{{
    :root{{--bg:#fff;--panel:#fff;--panel2:#f5f5f5;--line:#c9c9c9;--txt:#111;--muted:#555;--accent:#4b5563;--gold:#a9791a}}
    @page{{size:A4;margin:14mm}}
    html,body{{background:#fff}}
    .wrap{{max-width:none;margin:0;padding:0}}
    .tlback{{display:none}}
    .tlpage-div{{border-top-color:#111}}
    .tlbar{{display:none}}
    .tlrow{{break-inside:avoid;page-break-inside:avoid;padding-bottom:12px}}
    .tlbody{{font-size:11.5pt;line-height:1.5}}
    .tldate .tlmd{{font-size:11pt}}
    .tldate .tly{{font-size:9pt}}
    .tldot{{border-color:#fff}}
    .tlsrc a{{color:#555;border:none}}
    .tlsrc{{break-inside:avoid}}
  }}
</style>
</head>
<body>
<div class="wrap">
  <a class="tlback" href="{home}">{back}</a>
  <hr class="tlpage-div">
  <h1 class="tlpage-h"><span class="tlpage-tag">{tag}</span>{head}</h1>
  <div class="tlbar">
    <div class="tlfilters">
      <button class="tlfbtn on" data-f="all">{f_all}</button>
      <button class="tlfbtn" data-f="q">{f_qonly}</button>
      <button class="tlfbtn" data-f="ex">{f_qex}</button>
    </div>
    <button class="tldlbtn" id="tldl">{dl}</button>
  </div>
  {rows}
  {sources}
</div>
<script src="https://cdn.jsdelivr.net/npm/twemoji@14.0.2/dist/twemoji.min.js" crossorigin="anonymous"></script>
<script>if(window.twemoji)twemoji.parse(document.body,{{folder:'svg',ext:'.svg'}});</script>
<script>{tlscript}</script>
</body>
</html>
"""


# 요약 풀에 우선 넣을 '메이저/공신력' 매체 힌트(카타르 현지는 별도로 최우선 고정)
MAJOR_HINTS = [
    "qatar news agency", "qna", "gulf times", "peninsula", "qatar tribune", "doha news",
    "al jazeera", "aljazeera", "lusail",
    "yonhap", "연합", "뉴시스", "newsis", "뉴스1", "news1", "ytn", "kbs", "mbc", "sbs", "jtbc",
    "노컷", "nocut", "nocutnews",
    "조선", "chosun", "중앙", "joongang", "joins", "동아", "donga",
    "한겨레", "hani", "경향", "khan", "kyunghyang", "서울신문", "seoul", "문화일보", "munhwa",
    "매일경제", "매경", "mk.co", "maeil", "한국경제", "hankyung",
    "파이낸셜뉴스", "fnnews", "이데일리", "edaily", "머니투데이", "moneytoday", "서울경제", "sedaily",
    "reuters", "ap news", "apnews", "associated press", "afp", "bloomberg", "cnn", "bbc",
    "the guardian", "washington post", "new york times", "nytimes", "wall street journal", "wsj",
    "financial times", "ft.com", "economist", "이코노미스트", "cnbc", "npr", "politico", "axios", "semafor",
    "al arabiya", "al-arabiya", "middle east eye", "middle east institute", "al monitor", "al-monitor",
    "times of israel", "jerusalem post", "the national", "anadolu", "amwaj",
    "irna", "press tv", "presstv", "tehran times", "mehr", "al-alam", "tasnim",
]

def _is_major(x):
    s = (x.get("source") or "").lower()
    return any(m in s for m in MAJOR_HINTS)

def _build_quicklink_hints():
    """관련 링크(QUICK_LINKS)에 등록된 매체·기관명을 소스 매칭용 힌트로 추출 — 이 목록 매체 기사는 무조건 유지."""
    hints = set()
    _skip = {"news", "www", "en", "english", "world", "section", "hub", "com", "co", "kr", "org", "x", "the"}
    for _cat, links in QUICK_LINKS.items():
        for name, url in links:
            base = re.split(r"[—\(\|·]", name)[0].strip().lower()
            if len(base) >= 4:                      # 짧은 약칭(ap·cnn·kbs 등)은 오탐 위험 → 제외(이미 MAJOR_HINTS로 유지됨)
                hints.add(base)
            m = re.search(r"https?://([^/]+)", url or "")
            if m:
                core = m.group(1).lower().replace("www.", "").split(".")[0]
                if len(core) >= 4 and core not in _skip:
                    hints.add(core)
    return hints

QUICKLINK_HINTS = _build_quicklink_hints()

def _in_quicklinks(x):
    s = (x.get("source") or "").lower()
    return any(h in s for h in QUICKLINK_HINTS)

def _is_core(x):
    return has((x.get("title") or "") + " " + (x.get("desc") or ""), CORE_KW)

_STORY_STOP = {"the","a","an","of","to","in","on","for","and","or","is","are","was","were","with",
               "as","at","by","from","that","this","its","his","her","after","over","amid","says","say",
               "및","the","속보","단독","종합","영상","포토","사진"}

def _story_toks(title):
    ws = re.findall(r"[a-z0-9]+|[가-힣]{2,}", (title or "").lower())
    return set(w for w in ws if len(w) >= 2 and w not in _STORY_STOP)

def _dedupe_stories(items):
    """near-duplicate(사실상 같은 기사) 정리 — 메이저 매체 버전을 대표로 우선 유지, 원래 순서 보존."""
    order = sorted(range(len(items)), key=lambda i: 0 if _is_major(items[i]) else 1)
    reps, keep = [], set()
    for i in order:
        ts = _story_toks(items[i].get("title", ""))
        if _is_major(items[i]):    # 메이저 매체는 이슈 중복이라도 무조건 유지
            keep.add(i)
            if len(ts) >= 5:
                reps.append(ts)    # 단, 소형매체 중복은 계속 억제하도록 대표로는 등록
            continue
        if len(ts) < 5:            # 너무 짧은 제목은 과합침 위험 → 그대로 유지
            keep.add(i); continue
        dup = False
        for kts in reps:
            uni = len(ts | kts)
            if uni and len(ts & kts) / uni >= 0.7:   # 70% 이상 겹치면 동일 기사로 간주(보수적)
                dup = True; break
        if not dup:
            reps.append(ts); keep.add(i)
    return [x for j, x in enumerate(items) if j in keep]

def filter_minor(items):
    """① 유지보장: 메이저 매체·관련링크 등록매체·카타르 관련·핵심 토픽·보고서는 무조건 유지.
       ② 그 외 소형매체 주변부 단발기사는 제외. ③ near-duplicate 정리. (목록=모니터링 건수 동시 감소 → 일치 유지)"""
    kept = [x for x in items
            if _is_major(x) or _in_quicklinks(x) or x.get("qatar") or x.get("region") == "qatar"
            or x.get("report") or _is_core(x)]
    return _dedupe_stories(kept)

def build_issue_pool(items):
    """사안 요약용 풀: 원산지·속보성 우선(카타르 현지 → 해외 글로벌·미국·유럽 → 이란·역내 → 국내 한국·보완).
    국내 언론이 같은 사안을 다수 전재해 풀이 국내 위주로 쏠리지 않도록 권역별 상한을 두고 1차 정보원을 앞세움."""
    maj = lambda lst: [x for x in lst if _is_major(x)] + [x for x in lst if not _is_major(x)]
    qatar = [x for x in items if x["qatar"] or x["region"] == "qatar"]
    rest = [x for x in items if not (x["qatar"] or x["region"] == "qatar")]
    overseas = [x for x in rest if x["region"] == "overseas"]   # 글로벌·미국·유럽 등 1차/속보 정보원
    iran = [x for x in rest if x["region"] == "iran"]           # 이란·역내 1차 정보원
    korea = [x for x in rest if x["region"] == "korea"]         # 국내(한국) — 보완적
    pool = maj(qatar)[:22] + maj(overseas)[:28] + maj(iran)[:10] + maj(korea)[:14]
    return pool[:POOL_FOR_ISSUES]


def _issue_base_dt():
    return datetime(ISSUE_BASE[0], ISSUE_BASE[1], ISSUE_BASE[2], 7, 0, tzinfo=TZ)

def _slot_of(now_q):
    """이번 회차가 대표하는 브리핑 슬롯(직전 07:00/15:30 경계)과 라벨(0700/1530)."""
    am = now_q.replace(hour=7, minute=0, second=0, microsecond=0)
    pm = now_q.replace(hour=15, minute=30, second=0, microsecond=0)
    if now_q >= pm:
        return pm, "1530"
    if now_q >= am:
        return am, "0700"
    prev = (now_q - timedelta(days=1)).replace(hour=15, minute=30, second=0, microsecond=0)
    return prev, "1530"

def _daily_no(slot_dt):
    base = _issue_base_dt()
    if slot_dt < base:
        return None
    d = (slot_dt.date() - base.date()).days
    return d * 2 + (1 if slot_dt.hour == 7 else 2)

def _first_weekly_sunday():
    b = _issue_base_dt().date()
    return b + timedelta(days=(WEEKLY_WEEKDAY - b.weekday()) % 7)

def _weekly_no(sun_date):
    first = _first_weekly_sunday()
    if sun_date < first:
        return None
    return (sun_date - first).days // 7 + 1

def _archive_meta(fname):
    """아카이브 파일명 → dict(kind, dt, lang, no, m, d[, hh, mm]). 언어접미사 없으면 ko로 간주."""
    n = fname[:-5] if fname.endswith(".html") else fname
    parts = n.split("-")
    try:
        if parts[0] == "d" and len(parts) >= 3:
            ymd, hhmm = parts[1], parts[2]
            lang = parts[3] if len(parts) >= 4 and parts[3] in LANGS else "ko"
            y, m, d = int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8])
            hh, mm = (7, 0) if hhmm == "0700" else (15, 30)
            slot = datetime(y, m, d, hh, mm, tzinfo=TZ)
            return {"kind": "daily", "dt": slot, "lang": lang, "no": _daily_no(slot),
                    "m": m, "d": d, "hh": hh, "mm": mm}
        if parts[0] == "w" and len(parts) >= 2:
            ymd = parts[1]
            lang = parts[2] if len(parts) >= 3 and parts[2] in LANGS else "ko"
            y, m, d = int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8])
            sd = datetime(y, m, d, 7, 0, tzinfo=TZ)
            return {"kind": "weekly", "dt": sd, "lang": lang, "no": _weekly_no(sd.date()), "m": m, "d": d}
    except Exception:
        return None
    return None


def _archive_label_text(meta, L):
    if meta["kind"] == "daily":
        _wd = L.get("wdays", ["","","","","","",""])[meta["dt"].weekday()]
        tail = f"{meta['m']:02d}/{meta['d']:02d}({_wd}) {meta['hh']:02d}:{meta['mm']:02d}"
        if not meta["no"]:
            return L["daily_demo"] + " · " + tail
        label = L["no_only"].format(n=meta["no"]) + " " + tail
        # 주간은 별도 드롭다운에서 검색하므로 일간 라벨에 '(주간 포함)' 표기하지 않음
        return label
    tail = f"~{meta['m']:02d}/{meta['d']:02d}"
    return (L["weekly_no"].format(n=meta["no"]) + " · " + tail) if meta["no"] else (L["arch_weekly"] + " " + tail)


# ════════════════════════════════════════════════════════════════════════
# 팩트 정합성 검증 레이어
#   A) 생성된 요약·정부동향 불릿을 '그 불릿이 인용한 근거 기사'와 대조(AI 검증)
#      → 근거에 없는 문장·절 제거/교정(무근거 창작·과장 차단)
#   B) 정부동향 불릿의 링크를 '실제로 그 주장을 뒷받침하는 기사'로 재바인딩
#      (요약≠링크 불일치 제거). 뒷받침 기사가 없으면 그 불릿은 버림.
#   C) 근거 확대: 스니펫(desc)만으론 얇으므로 인용 기사 원문 본문을 best-effort fetch.
#      구글뉴스 래퍼는 리다이렉트/원문URL 추출 시도, 실패 시 스니펫으로 폴백.
#   모든 단계는 실패해도 빌드가 죽지 않도록 방어적(예외 시 원본 유지).
# ════════════════════════════════════════════════════════════════════════
FULLTEXT_MAX = 2400          # 근거로 쓸 원문 본문 최대 길이(자)
FETCH_TIMEOUT = 10           # 개별 기사 fetch 타임아웃(초)
VERIFY_SRC_LIMIT = 6         # 불릿당 검증에 넣는 근거 기사 최대 수
FULLTEXT_BUDGET = 28         # 회차당 원문 fetch 총 상한(초과분은 스니펫만 사용 → 회차 시간 폭주 방지)
_FULLTEXT_CACHE = {}
_FULLTEXT_FETCHES = [0]      # 회차당 실제 fetch 횟수 카운터(리스트로 가변 유지)
_SCRIPT_STYLE_RE = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>", re.S | re.I)


def _http_get(url, timeout=FETCH_TIMEOUT):
    import urllib.request
    import gzip
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; MideastMediaMonitor/1.0)",
        "Accept-Language": "en,ar,ko;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(1_500_000)                      # 1.5MB 상한(대형 페이지 방지)
        if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
            try:
                raw = gzip.decompress(raw)
            except Exception:
                pass
        enc = "utf-8"
        m = re.search(r"charset=([\w-]+)", r.headers.get("Content-Type", "") or "")
        if m:
            enc = m.group(1)
        return raw.decode(enc, "replace"), r.geturl()


def _resolve_article_url(x):
    """기사 실제 URL 반환. 구글뉴스 래퍼면 원문 URL 추출 시도. 불가하면 None."""
    link = x.get("link") or ""
    hm = re.search(r"https?://([^/]+)", link)
    host = hm.group(1).lower() if hm else ""
    if not host:
        return None
    if "news.google.com" not in host:
        return link                                   # 직접 링크 → 그대로 fetch
    try:
        html_, final = _http_get(link)
        if "news.google.com" not in (final or ""):
            return final                              # 리다이렉트로 실제 기사 도달
        for pat in (r'data-n-au="(https?://[^"]+)"',
                    r'rel="noopener"[^>]*href="(https?://(?!news\.google\.com)[^"]+)"',
                    r'<a[^>]+href="(https?://(?!news\.google\.com)[^"]+)"'):
            mm = re.search(pat, html_)
            if mm:
                return mm.group(1)
    except Exception as ex:
        _diag(f"[verify] url resolve fail: {ex}")
    return None


# ── 표시용 링크 원문 승격 ─────────────────────────────────────────────
# 정부동향 등 화면 링크는 구글뉴스 RSS 래퍼(news.google.com/rss/articles/…)로 붙는다.
#   라벨(BBC 등)은 맞지만 클릭 시 구글뉴스를 거친다 → 실제 원문 URL로 승격(가능한 것만).
#   해석은 네트워크가 필요 → 실제 발행 실행(GitHub Actions)에서만 동작, 실패 시 원본 유지(안전).
#   회차 간 유지되는 커밋 캐시(gnews_urls.json)와 회차 예산으로 지연을 억제.


def _gnews_decode(gurl, timeout=10):
    """구글뉴스 RSS 래퍼(news.google.com/rss/articles/CBMi…)를 실제 원문 URL로 디코딩.
    신식 불투명 포맷은 base64에 URL이 없어 → 기사 페이지에서 서명·타임스탬프를 받아
    구글 batchexecute API로 원문 URL을 해석한다. 실패 시 None(호출측이 원본 유지)."""
    import urllib.request
    import urllib.parse
    m = re.search(r"/articles/([^?/]+)", gurl or "")
    if not m:
        return None
    art = m.group(1)
    # 1) 기사 페이지에서 서명(data-n-a-sg)·타임스탬프(data-n-a-ts) 취득
    html_, _ = _http_get("https://news.google.com/rss/articles/" + art, timeout=timeout)
    sg = re.search(r'data-n-a-sg="([^"]+)"', html_)
    ts = re.search(r'data-n-a-ts="([^"]+)"', html_)
    if not (sg and ts):
        return None
    # 2) batchexecute 로 원문 URL 요청(내부 protobuf 배열은 구글 규격 고정값)
    inner = ('["garturlreq",[["X","X",["X","X"],null,null,1,1,"US:en",null,1,null,null,'
             'null,null,null,0,1],"X","X",1,[1,1,null,1,1,1,1,0,1,0,1],1,1,null,0,0,null,0],'
             '"%s",%s,"%s"]') % (art, ts.group(1), sg.group(1))
    freq = json.dumps([[["Fbv4je", inner, None, "generic"]]])
    body = ("f.req=" + urllib.parse.quote(freq)).encode()
    req = urllib.request.Request(
        "https://news.google.com/_/DotsSplashUi/data/batchexecute",
        data=body,
        headers={"User-Agent": "Mozilla/5.0 (compatible; MideastMediaMonitor/1.0)",
                 "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        resp = r.read().decode("utf-8", "ignore")
    mm = re.search(r'garturlres\\",\\"(.*?)\\"', resp)
    if not mm:
        return None
    u = (mm.group(1).replace("\\/", "/").replace("\\u0026", "&")
         .replace("\\u003d", "=").replace("\\u003f", "?"))
    return u if u.startswith("http") and "news.google" not in u else None


_GNEWS_URL_CACHE = None
_GNEWS_RESOLVE_BUDGET = [220]       # 회차당 실제 네트워크 해석 건수 상한(정부동향·이슈·기사목록 공용)
_GNEWS_TIME_BUDGET = 150.0         # 회차당 URL 해석 벽시계 상한(초) — 이 시간 넘으면 이후는 원본 유지
_GNEWS_T0 = [None]
# 구글뉴스 래퍼 원문 승격 기본 OFF — 신식 불투명 포맷은 리다이렉트·batchexecute 두 방식 모두
#   프로덕션에서 0% 성공(구글 consent-wall/규격/레이트리밋 추정). 샌드박스는 구글 접속 차단이라
#   현장 디버깅이 불가 → 회차마다 220건 헛시도로 시간만 소모하므로 비활성화(래퍼는 브라우저에서
#   리다이렉트로 정상 동작). 향후 디버깅 시 RESOLVE_GNEWS=1 로 켜서 실험 가능.
_GNEWS_ENABLED = os.environ.get("RESOLVE_GNEWS", "0") == "1"


def _load_gnews_cache():
    global _GNEWS_URL_CACHE
    if _GNEWS_URL_CACHE is None:
        try:
            with open("gnews_urls.json", encoding="utf-8") as fh:
                d = json.load(fh)
            _GNEWS_URL_CACHE = d if isinstance(d, dict) else {}
        except Exception:
            _GNEWS_URL_CACHE = {}
    return _GNEWS_URL_CACHE


def _save_gnews_cache():
    if _GNEWS_URL_CACHE is None:
        return
    try:
        with open("gnews_urls.json", "w", encoding="utf-8") as fh:
            json.dump(_GNEWS_URL_CACHE, fh, ensure_ascii=False, indent=0)
    except Exception as ex:
        print(f"[warn] gnews_urls.json save failed: {ex}")


def _resolve_display_url(url):
    """구글뉴스 래퍼 URL → 실제 원문 URL. 실패 시 원본 반환(브라우저에선 리다이렉트로 동작)."""
    if not _GNEWS_ENABLED:                 # 기본 비활성(위 주석 참고) → 원본 그대로
        return url
    if not url or ("news.google.com" not in url and "/rss/articles/" not in url):
        return url
    cache = _load_gnews_cache()
    if url in cache:                       # 성공(원문)·실패("") 모두 캐시 → 재시도 안 함
        return cache[url] or url
    if _GNEWS_RESOLVE_BUDGET[0] <= 0:
        return url
    now = time.time()                      # 벽시계 예산 초과 시 이후는 해석 생략(원본 유지 → 작업시간 폭주 방지)
    if _GNEWS_T0[0] is None:
        _GNEWS_T0[0] = now
    elif now - _GNEWS_T0[0] > _GNEWS_TIME_BUDGET:
        return url
    _GNEWS_RESOLVE_BUDGET[0] -= 1
    real = None
    try:
        # 신식 구글뉴스 래퍼는 batchexecute 디코딩이 정공법(리다이렉트/정규식 추출은 실패) → 우선 시도.
        real = _gnews_decode(url) or _resolve_article_url({"link": url})
    except Exception as ex:
        _diag(f"[gov] url resolve fail: {ex}")
    if real and real.startswith("http") and "news.google.com" not in real:
        cache[url] = real
        return real
    cache[url] = ""                        # 해석 실패 기록(다음 회차 재시도 방지) → 원본 사용
    return url


def _resolve_gov_links(gov):
    """정부동향 각 불릿의 관련보도 링크를 실제 원문 URL로 승격(가능한 것만). 그 외는 원본 유지."""
    if not gov:
        return gov
    changed = 0
    for g in gov:
        if not isinstance(g, dict) or not g.get("links"):
            continue
        nl = []
        for pair in g["links"]:
            try:
                s, u = pair[0], pair[1]
            except Exception:
                nl.append(pair)
                continue
            ru = _resolve_display_url(u)
            if ru != u:
                changed += 1
            nl.append([s, ru])
        g["links"] = nl
    if changed:
        print(f"[info] gov links resolved to source URLs: {changed}")
    _save_gnews_cache()
    return gov


def _resolve_items_links(items):
    """표시 대상 기사(이슈 관련보도·전체 기사목록)의 link를 실제 원문 URL로 승격(가능한 것만).
    각 item.link를 제자리 갱신 → 이슈 박스·기사목록·엑셀/워드 내보내기 모두 동일하게 반영.
    예산(건수·시간)·캐시로 작업시간 억제, 실패 시 원본 유지(리다이렉트로 정상 동작)."""
    if not items:
        return items
    changed = 0
    for x in items:
        u = x.get("link") or ""
        if "news.google.com" not in u and "/rss/articles/" not in u:
            continue
        ru = _resolve_display_url(u)
        if ru != u:
            x["link"] = ru
            changed += 1
    if changed:
        print(f"[info] article links resolved to source URLs: {changed} "
              f"(budget left {_GNEWS_RESOLVE_BUDGET[0]})")
    _save_gnews_cache()
    return items


def _fulltext(x):
    """근거용 기사 본문(best-effort). 실패 시 ''. 링크 기준 캐시 + 회차 예산 상한."""
    link = x.get("link") or ""
    if link in _FULLTEXT_CACHE:
        return _FULLTEXT_CACHE[link]
    if _FULLTEXT_FETCHES[0] >= FULLTEXT_BUDGET:       # 예산 소진 → 스니펫만 사용
        return ""
    _FULLTEXT_FETCHES[0] += 1
    text = ""
    try:
        url = _resolve_article_url(x)
        if url:
            html_, _ = _http_get(url)
            html_ = _SCRIPT_STYLE_RE.sub(" ", html_)
            html_ = re.sub(r"<[^>]+>", " ", html_)
            text = re.sub(r"\s+", " ", html_).strip()[:FULLTEXT_MAX]
    except Exception as ex:
        _diag(f"[verify] fulltext fail: {ex}")
    _FULLTEXT_CACHE[link] = text
    return text


def _src_block(pool, ids, use_fulltext=True, limit=VERIFY_SRC_LIMIT):
    """검증에 넣을 근거 기사 블록 문자열과 실제 사용된 id 목록."""
    lines, used = [], []
    for i in ids[:limit]:
        if not (isinstance(i, int) and 0 <= i < len(pool)):
            continue
        x = pool[i]
        g = (x.get("desc") or "")[:DESC_MAX]
        if use_fulltext:
            ft = _fulltext(x)
            if ft:
                g = (g + " || 본문: " + ft)[:FULLTEXT_MAX]
        used.append(i)
        lines.append(f"[{i}] ({x.get('source', '')}) {x.get('title', '')} :: {g}")
    return "\n".join(lines), used


def _verify_one(bullet, src_text):
    """단일 불릿을 근거 기사로 검증. 반환 {"text": 교정문 or None(=제거), "support_ids":[...]} (실패 시 None).
    불릿 1개씩 검증해 '결과 개수 불일치'를 원천 차단(정렬 보장)."""
    prompt = (
        "당신은 주카타르대사관 상황실의 사실검증 편집자입니다. 아래 [근거 기사]만을 사용해 [불릿]의 사실성을 엄격히 검증하세요.\n"
        "판정(verdict):\n"
        "- supported: 불릿의 핵심 주장(행위주체·행위·수치·지명·날짜)이 근거 기사로 뒷받침됨.\n"
        "- partial: 대체로 맞지만 근거 기사에 '없는' 절·행위주체·수치가 섞임 → 그 부분만 제거한 교정문(fixed) 제시.\n"
        "- unsupported: 근거 기사에 전혀 없거나 근거와 모순됨 → 제거 대상.\n"
        "【판정 원칙】 근거 기사에 '전혀 없거나 모순되는' 내용만 문제삼으세요. 근거에 방향이 일치하면 세부 수치가 조금 적어도 supported로 두세요(과잉삭제 금지). "
        "특히 근거에 등장하지 않는 **새 행위주체가 어떤 행위를 했다는 서술(예: 근거에 없는 국가가 '환영·규탄·합의')**이나 **지어낸 수치·날짜**는 partial(그 절 제거) 또는 unsupported로 처리하세요. "
        "교정문은 한국어 개조식·명사형 종결('-함/-음/-됨/-임') 유지, 원문에 없는 새 사실 추가 절대 금지.\n"
        "support_ids(그 주장을 실제로 뒷받침하는 근거 기사 id 정수 배열)도 반환(없으면 []).\n"
        "출력은 오직 JSON: {\"verdict\":\"supported|partial|unsupported\",\"fixed\":\"교정문(partial일 때, 아니면 원문)\",\"support_ids\":[0]}\n\n"
        "[불릿]\n" + str(bullet) + "\n\n[근거 기사]\n" + src_text)
    out = gemini_generate(prompt, json_mode=True)
    if not out:
        return None
    try:
        d = json.loads(out)
        if not isinstance(d, dict):
            return None
        v = (d.get("verdict") or "").strip().lower()
        sids = [i for i in (d.get("support_ids") or []) if isinstance(i, int)]
        if v == "unsupported":
            return {"text": None, "support_ids": sids}
        if v == "partial":
            return {"text": _clean_bullet(d.get("fixed") or "") or bullet, "support_ids": sids}
        return {"text": bullet, "support_ids": sids}
    except Exception as ex:
        _diag(f"[verify] parse fail: {ex}")
        return None


def _verify_bullets(bullets, src_text):
    """불릿들을 1개씩 검증해 bullets와 같은 순서·길이로 반환.
    [{"text": 교정문 or None(=제거), "support_ids": [...]}]. 전부 검증 실패면 None(→ 호출부에서 원본 유지)."""
    if not bullets or not src_text.strip():
        return None
    out, any_ok = [], False
    for b in bullets:
        r = _verify_one(b, src_text)
        if r is None:
            out.append({"text": b, "support_ids": []})   # 이 불릿만 검증 실패 → 원문 유지(안전)
        else:
            any_ok = True
            out.append(r)
    return out if any_ok else None


def verify_issues(issues, pool):
    """각 이슈 summary 문장을 그 이슈 인용 기사로 검증 — 무근거 문장 제거·교정. 실패/전멸 시 원본 유지."""
    if not issues:
        return issues
    out, changed = [], 0
    for iss in issues:
        if not isinstance(iss, dict):
            continue
        sums = [s for s in (iss.get("summary") or []) if isinstance(s, str) and s.strip()]
        ids = [i for i in (iss.get("ids") or []) if isinstance(i, int)]
        if not (sums and ids):
            out.append(iss)
            continue
        src, _u = _src_block(pool, ids)
        v = _verify_bullets(sums, src)
        if not v:
            out.append(iss)
            continue
        newsum = [r["text"] for r in v if r.get("text")]
        if len(newsum) != len(sums):
            changed += 1
        if newsum:
            out.append({**iss, "summary": newsum})
        # summary가 전부 무근거로 제거되면 그 이슈는 신뢰 근거가 없으므로 통째 제외
    if not out:
        return issues                                 # 전멸 방지(안전)
    if changed:
        print(f"[info] verify_issues: {changed} issue(s) had unsupported lines trimmed/removed")
    return out


def verify_gov(gov, pool):
    """정부동향 불릿을 '현재 붙은 링크의 기사'로 검증 — 무근거면 제거, 통과분은 링크를 근거 기사로 재바인딩(B)."""
    if not gov:
        return gov
    url2id = {}
    for i, x in enumerate(pool):
        u = x.get("link")
        if u and u not in url2id:
            url2id[u] = i
    out, dropped = [], 0
    for g in gov:
        if not isinstance(g, dict) or not g.get("t"):
            continue
        ids = [url2id[u] for (_s, u) in (g.get("links") or []) if u in url2id]
        if not ids:
            out.append(g)                             # 역추적할 근거 기사가 없으면 검증 불가 → 원본 유지
            continue
        src, _u = _src_block(pool, ids)
        v = _verify_bullets([g["t"]], src)
        if not v:
            out.append(g)
            continue
        r = v[0]
        if not r.get("text"):
            dropped += 1
            continue                                  # unsupported → 제거
        sids = r.get("support_ids") or ids
        # 검증 통과(supported/partial) 시, 원래 붙어 있던 '카타르 현지·1차 매체' 근거는 유지 —
        #   원문 fetch 실패 등으로 검증기 support_ids에서 누락돼 카타르 1차 출처가 떨어지는 것 방지.
        _QSRC = ("qatar", "aljazeera", "peninsula", "gulf times", "qna", "tribune", "lusail", "doha")
        _qat_ids = [i for i in ids if isinstance(i, int) and 0 <= i < len(pool)
                    and (pool[i].get("region") == "qatar"
                         or any(k in (pool[i].get("source", "") or "").lower() for k in _QSRC))]
        sids = list(dict.fromkeys(list(sids) + _qat_ids))[:5]
        newlinks, seen = [], set()
        for i in sids:
            if isinstance(i, int) and 0 <= i < len(pool):
                u = pool[i].get("link")
                if u and u not in seen:
                    seen.add(u)
                    newlinks.append((pool[i].get("source", ""), u))
        out.append({"t": r["text"], "links": newlinks or g.get("links")})
    if dropped:
        print(f"[info] verify_gov: dropped {dropped} unsupported gov bullet(s)")
    return out


# ── 정부 동향 관련보도: '영문 출처 최소 1개' 보장 ────────────────────────────────
# 이 페이지는 국문·영문·아랍어 3개 판으로 나가는데, 정부 동향 불릿에 아랍어 매체 링크만 붙으면
# 영문판 독자는 원문을 확인할 길이 없다(생명선 #4 '관련 기사 링크'). gemini_qatar_gov 프롬프트에
# '영문 병기' 지시가 이미 있지만 AI가 아랍어 id만 고르는 사례가 반복돼(08-29 15:30, 08-31 15:30)
# 지시만으로는 못 막는다 → 생성·검증이 끝난 뒤 결정론적으로 점검하고, 부족하면 '같은 사안'을
# 보도한 영문 기사만 골라(고르기 + 근거검증 2단) 보강한다. 확신이 없으면 아무것도 붙이지 않는다.
_GOV_EN_PREF = ("qatar news agency", "qna", "gulf times", "peninsula", "qatar tribune", "doha news",
                "al jazeera", "aljazeera", "lusail", "reuters", "ap news", "apnews", "afp",
                "anadolu", "al arabiya", "the national", "middle east eye", "bloomberg", "bbc", "cnn")
_GOV_EN_QKW = ("qatar", "qatari", "doha", "emir", "qatarenergy", "qna", "al udeid", "tamim",
               "sheikh mohammed bin abdulrahman")
_LETTER_RE = re.compile(r"[^\W\d_]", re.UNICODE)
_LATIN_RE = re.compile(r"[A-Za-z]")


def _is_latin_source(name):
    """매체명이 라틴문자(영문) 표기인가 — 영문판 독자가 읽을 수 있는 출처인지의 판정 기준.
    'Gulf Times'·'Anadolu Ajansı'·'cbs19.tv' → True / 'وزارة الخارجية القطرية'·'연합뉴스' → False."""
    s = name or ""
    lat = len(_LATIN_RE.findall(s))
    return lat >= 3 and lat >= (len(_LETTER_RE.findall(s)) - lat)


def _gov_en_candidates(pool, exclude_urls, limit=28):
    """영문 보강 후보 — 라틴문자 매체 + 카타르 관련 기사. 카타르 현지·주요 영문 매체 우선."""
    cands, seen = [], set(exclude_urls or ())
    for i, x in enumerate(pool):
        u = x.get("link")
        if not u or u in seen:
            continue
        src = x.get("source") or ""
        if not _is_latin_source(src):
            continue
        blob = f"{src} {x.get('title', '')} {x.get('desc', '')}".lower()
        # 카타르 관련성: 수집 단계가 이미 매긴 플래그(qatar/region) 또는 본문 키워드 중 하나면 후보.
        #   (제목에 'Qatar'가 없어도 카타르 기사로 분류된 건이 빠지지 않게 — 후보 누락 방지)
        if not (x.get("qatar") or x.get("region") == "qatar"
                or any(k in blob for k in _GOV_EN_QKW)):
            continue
        seen.add(u)
        cands.append((0 if any(p in src.lower() for p in _GOV_EN_PREF) else 1, i, x))
    cands.sort(key=lambda t: (t[0], t[1]))
    return [x for _p, _i, x in cands[:limit]]


def _gov_pick_en(bullet, cands):
    """[영문 후보]에서 그 불릿과 '같은 사안'을 직접 보도한 기사 id(최대 2)를 고름. 애매하면 []."""
    lines = [f"{n}: ({x.get('source', '')}) {x.get('title', '')} :: {(x.get('desc') or '')[:DESC_MAX]}"
             for n, x in enumerate(cands)]
    prompt = (
        "당신은 주카타르대사관 상황실의 자료 편집자입니다. 아래 [정부 동향]과 **정확히 같은 사안"
        "(같은 카타르 정부 행위)**을 직접 보도한 영문 기사만 [영문 기사 목록]에서 고르세요.\n"
        "【엄격】 같은 국면·배경이지만 그 '카타르 정부 행위' 자체를 보도하지 않은 기사(그 사건을 촉발한 "
        "타국의 공격·성명, 다른 나라·기구의 규탄, 배경 해설, 관련 시황 기사 등)는 절대 고르지 마세요. "
        "조금이라도 확신이 없으면 고르지 마세요 — 무관한 링크가 붙는 것이 링크가 없는 것보다 훨씬 나쁩니다.\n"
        "최대 2개. 해당 기사가 없으면 빈 배열.\n"
        "출력은 오직 JSON: {\"ids\":[0]}\n\n"
        "[정부 동향]\n" + str(bullet) + "\n\n[영문 기사 목록]\n" + "\n".join(lines))
    out = gemini_generate(prompt, json_mode=True)
    if not out:
        return []
    try:
        ids = json.loads(out).get("ids")
    except Exception as ex:
        _diag(f"[gov-en] pick parse fail: {ex}")
        return []
    if not isinstance(ids, list):
        return []
    picked = []
    for n in ids:
        if isinstance(n, int) and 0 <= n < len(cands) and n not in picked:
            picked.append(n)
        if len(picked) >= 2:
            break
    return picked


def _gov_ensure_en_link(gov, pool):
    """정부 동향 각 불릿에 영문 출처가 하나도 없으면(아랍어 등 비라틴 매체만) 영문 기사를 보강.
    2단 안전장치: (1) 같은 사안만 고르는 엄격 선별 → (2) 기존 검증기(_verify_bullets)로 근거 재확인.
    둘 중 하나라도 실패·불확실하면 아무것도 붙이지 않는다(fail-open은 '누락' 방향으로만)."""
    if not gov:
        return gov
    added, still = 0, []
    for g in gov:
        if not isinstance(g, dict) or not g.get("t"):
            continue
        links = [p for p in (g.get("links") or []) if p and len(p) > 1]
        if any(_is_latin_source(p[0]) for p in links):
            continue                                   # 이미 영문 출처 있음
        cands = _gov_en_candidates(pool, {p[1] for p in links})
        ids = _gov_pick_en(g["t"], cands) if cands else []
        ok = []
        if ids:
            src, used = _src_block(cands, ids, use_fulltext=False, limit=2)
            v = _verify_bullets([g["t"]], src) if src else None
            sup = set(v[0].get("support_ids") or []) if v else set()
            ok = [i for i in used if i in sup]          # 검증기가 실제 근거로 인정한 것만
        ok = ok[:max(1, 6 - len(links))]               # 칩이 과도하게 길어지지 않게 총 6개까지
        if ok:
            g["links"] = list(links) + [(cands[i].get("source", ""), cands[i].get("link")) for i in ok]
            added += len(ok)
        else:
            still.append((g["t"] or "")[:70])
    if added:
        print(f"[info] gov EN-link backfill: added {added} English source link(s)")
    for t in still:
        print(f"[warn] gov bullet has no English source link (Arabic/non-Latin only): {t}")
    return gov


def _dedup_gov(gov):
    """정부 동향 불릿 중 '같은 사안'을 여러 개로 쪼갠 중복을 결정론적으로 병합(누락 없이 하나로).
    판정: (a) 두 불릿의 링크 URL 교집합 비율이 높거나(작은 쪽의 60%↑ — 부분집합 포함),
          (b) 불릿 본문이 거의 동일(유사도 0.85↑)하면 같은 사안으로 본다.
    병합: 링크가 더 많은(=더 완결된) 불릿의 본문을 남기고, 나머지의 고유 링크만 합쳐(최대 5) 흡수.
    (예: '오만-이란 호르무즈 협상 진전' 사안이 두 불릿으로 갈릴 때 하나로 합침 — 08-11 15:30 #1=#4 재발 방지.)"""
    import difflib
    items = [g for g in (gov or []) if isinstance(g, dict) and g.get("t")]
    if len(items) < 2:
        return gov

    def norm_url(u):
        return (u or "").split("?")[0].strip().lower()

    def norm_txt(t):
        return re.sub(r"[^0-9a-z가-힣]+", "", (t or "").lower())

    def urls_of(g):
        return {norm_url(u) for (_s, u) in (g.get("links") or []) if u}

    kept = []
    for g in items:
        gu, gt = urls_of(g), norm_txt(g["t"])
        merged = False
        for k in kept:
            ku = urls_of(k)
            link_ov = (len(gu & ku) / min(len(gu), len(ku))) if (gu and ku) else 0.0
            txt_sim = difflib.SequenceMatcher(None, norm_txt(k["t"]), gt).ratio()
            if link_ov >= 0.6 or txt_sim >= 0.85:
                base, other = (k, g) if len(k.get("links") or []) >= len(g.get("links") or []) else (g, k)
                links, seen = [], set()
                for (s, u) in (base.get("links") or []) + (other.get("links") or []):
                    nu = norm_url(u)
                    if u and nu not in seen:
                        seen.add(nu)
                        links.append((s, u))
                    if len(links) >= 5:
                        break
                k["t"], k["links"] = base["t"], links
                merged = True
                break
        if not merged:
            kept.append(dict(g))
    if len(kept) < len(items):
        print(f"[info] dedup_gov: merged {len(items) - len(kept)} duplicate gov bullet(s)")
    return kept


# 정부 동향 위생 검사용 토큰 — AI가 프롬프트 규칙을 놓쳐도 결정론적으로 방어.
_GOV_SANE_ACTOR = ["카타르", "도하", "에미르", "아미르", "국왕", "총리", "부총리", "외교", "내무", "국방",
                   "mofa", "qna", "카타르통신", "카타르에너지", "qatarenergy", "gco", "아미리", "amiri", "qatar", "doha"]
_GOV_SANE_ACTION = ["촉구", "규탄", "성명", "발표", "중재", "통화", "회담", "협의", "환영", "비판", "항의",
                    "요청", "지지", "재확인", "밝힘", "밝혔", "논의", "제안", "경고", "합의", "서명", "선언",
                    "조율", "표명", "전달", "요구", "제기", "면담", "접견", "방문", "참석", "주재", "condemn",
                    "call", "urge", "welcome", "mediat", "statement", "meet", "sign", "announce"]
# 구체적 행위 없이 이런 추측·전망·해설로 '끝나는' 문장은 정부 '동향'이 아님.
_GOV_SANE_SPECUL = ["수 있음", "수 있다", "수 있을", "가능성", "전망됨", "전망이", "전망된다", "해석됨", "해석된다",
                    "우려됨", "우려된다", "보인다", "예상됨", "예상된다", "것으로 분석", "요인으로 작용", "여파", "함의를 지"]


def _gov_sanity_filter(gov):
    """정부 동향 불릿의 결정론적 위생 검사(AI 프롬프트 규칙 미준수 방어).
    제거 대상: (a) 카타르 정부 주체(카타르·도하·에미르·총리·외교부·QNA 등)가 문장에 전혀 없는 불릿,
              (b) 구체적 정부 행위(촉구·규탄·성명·중재·통화·회담 등)가 없이 추측·전망·여파 해설로만 이뤄진 불릿.
    (예: '이 사태는 …요인으로 작용할 수 있음'처럼 주체·행위 없는 파편/전망 문장 차단.)"""
    if not gov:
        return gov
    out, dropped = [], 0
    for g in gov:
        t = (g.get("t") or "") if isinstance(g, dict) else ""
        low = t.lower()
        has_actor = any(k in low for k in _GOV_SANE_ACTOR)
        has_action = any(v in low for v in _GOV_SANE_ACTION)
        specul_only = any(p in t for p in _GOV_SANE_SPECUL) and not has_action
        if not t.strip() or not has_actor or specul_only:
            dropped += 1
            continue
        out.append(g)
    if dropped:
        print(f"[info] gov_sanity: dropped {dropped} bullet(s) w/o Qatar actor or w/ speculation-only")
    return out


def _write_all_editions(metas):
    """전체 회차 색인 페이지(archive/all.html) — 매니페스트(최근 ARCHIVE_MANIFEST_DAYS일)에서 빠진
    과거 회차까지 모두 링크로 열람. 파일은 삭제·이동 없이 전부 보존되며 여기서 언제든 접근 가능.
    서버 생성·무JS(정적 링크)로 견고. 매 회차 덮어쓰기(고정 파일명, 누적 안 됨)."""
    by_lang = {}
    for (m, f) in metas:
        by_lang.setdefault(m["lang"], []).append((m, f))
    secs = []
    for lang in LANGS:
        L = LANG[lang]
        items = sorted(by_lang.get(lang, []), key=lambda mf: mf[0]["dt"], reverse=True)
        if not items:
            continue
        rows = "".join(
            f'<li><a href="{esc(SITE_BASE)}archive/{esc(f)}">{esc(_archive_label_text(m, L))}</a></li>'
            for (m, f) in items)
        secs.append(f'<section><h2>{esc(LANG_NAME.get(lang, lang))}</h2><ul>{rows}</ul></section>')
    html_doc = (
        "<!doctype html><html lang=\"ko\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        "<title>전체 회차 · Qatar Media Monitor</title>"
        "<style>body{font-family:system-ui,'Malgun Gothic',sans-serif;max-width:820px;margin:24px auto;"
        "padding:0 16px;color:#1a1a1a;line-height:1.5}h1{font-size:20px;margin:.2em 0}"
        "h2{font-size:15px;margin:22px 0 8px;color:#8a1c1c}ul{list-style:none;padding:0;margin:0}"
        "li{padding:5px 0;border-bottom:1px solid #eee}a{color:#0b57d0;text-decoration:none}"
        "a:hover{text-decoration:underline}.back{display:inline-block;margin-bottom:12px;font-size:13px}"
        ".note{color:#666;font-size:13px;margin:.3em 0 1em}</style></head><body>"
        f'<a class="back" href="{esc(SITE_BASE)}">← 모니터로 돌아가기</a>'
        "<h1>전체 회차 · All editions</h1>"
        "<p class=\"note\">최근 60일 회차는 각 페이지 상단 드롭다운에서, 그 이전 회차는 아래 목록에서 열람하세요. "
        "모든 회차 파일은 영구 보존됩니다.</p>"
        + "".join(secs) + "</body></html>")
    with open(os.path.join("archive", "all.html"), "w", encoding="utf-8") as fh:
        fh.write(html_doc)


def _load_run_history():
    """최근 발행 회차들의 수집량 이력(급감 발행 방어용). 없으면 []."""
    try:
        with open("state.json", encoding="utf-8") as fh:
            d = json.load(fh)
        h = d.get("history")
        return [int(x) for x in h if isinstance(x, (int, float))] if isinstance(h, list) else []
    except Exception:
        return []


def _save_run_history(count, now_utc):
    """이번 회차 수집량을 이력에 추가(최근 15회 유지) + 마지막 실행 기록."""
    try:
        try:
            with open("state.json", encoding="utf-8") as fh:
                d = json.load(fh)
        except Exception:
            d = {}
        h = [int(x) for x in (d.get("history") or []) if isinstance(x, (int, float))]
        h.append(int(count))
        d["history"] = h[-15:]
        d["last_items"] = int(count)
        d["last_run_utc"] = now_utc.strftime("%Y-%m-%d %H:%M UTC")
        with open("state.json", "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False, indent=1)
    except Exception as ex:
        print(f"[warn] state.json save failed: {ex}")


def _median(nums):
    s = sorted(nums)
    n = len(s)
    if n == 0:
        return 0
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def main():
    now_utc = datetime.now(timezone.utc)
    now_q = now_utc.astimezone(TZ)
    # 크론 조기 실행 보정: 07:00/15:30 경계 20분 전 이내에 실행되면 해당 경계 회차로 스냅(회차 번호·기간 선택 일관성 확보)
    _am = now_q.replace(hour=BOUNDARY_AM[0], minute=BOUNDARY_AM[1], second=0, microsecond=0)
    _pm = now_q.replace(hour=BOUNDARY_PM[0], minute=BOUNDARY_PM[1], second=0, microsecond=0)
    _grace = timedelta(minutes=20)
    if _am - _grace <= now_q < _am:
        now_q = _am
    elif _pm - _grace <= now_q < _pm:
        now_q = _pm
    # 멱등성: 정기 트리거(schedule·외부 dispatch)가 '이미 발행된 슬롯'을 다시 실행하지 않도록 스킵.
    #  → 늦게 발화한 GitHub 크론이 정시(외부 cron) 결과를 늦은 시각으로 덮어쓰거나 API를 낭비하는 것을 방지.
    #    push·수동(workflow_dispatch)은 항상 재생성(코드 반영·강제 발행용).
    _sd0, _ap0 = _slot_of(now_q)
    if os.environ.get("GITHUB_EVENT_NAME", "") in ("schedule", "repository_dispatch") \
            and os.path.exists(f"archive/d-{_sd0.strftime('%Y%m%d')}-{_ap0}-ko.html"):
        print(f"[skip] slot {_sd0.strftime('%Y%m%d')}-{_ap0} already published (event={os.environ.get('GITHUB_EVENT_NAME')})")
        return
    start_q, end_q, win_slot = window_bounds(now_q)
    label_ko = f"{LANG['ko']['win_' + win_slot]} (카타르시간)"   # LLM 프롬프트·로그용(한국어)
    items = collect(start_q.astimezone(timezone.utc), now_utc)
    _n0 = len(items); items = filter_minor(items)               # 소형매체 주변부·중복 정리(메이저·관련링크·카타르·핵심토픽·보고서는 유지)
    print(f"[info] filter_minor: {_n0} → {len(items)} (dropped {_n0 - len(items)})")
    # 급감 발행 방어(M2): 이번 수집량이 최근 발행 회차 중앙값의 50% 미만이면 발행 보류
    #   (피드 장애로 '빈 브리핑'이 정상 브리핑을 덮어쓰는 것 방지). FORCE_PUBLISH=1이면 우회.
    #   이력 3회 미만이면 미적용(부트스트랩). 보류 시 파일을 쓰지 않고 비정상 종료 → 워크플로가 커밋 안 함(기존 페이지 유지)+실패 알림.
    _force_publish = os.environ.get("FORCE_PUBLISH", "0") == "1"
    _hist = _load_run_history()
    if len(_hist) >= 3 and not _force_publish:
        _med = _median(_hist)
        if _med and _n0 < 0.5 * _med:
            raise SystemExit(
                f"[HOLD] 수집 급감으로 발행 보류: 이번 회차 {_n0}건 < 최근 {len(_hist)}회 중앙값 {_med:.0f}건의 50%. "
                f"기존 페이지 유지. 피드 장애 가능성 — 확인 후 정상이면 수동 실행에서 FORCE_PUBLISH를 켜 강제 발행하세요.")
    new_since_daily = start_q.astimezone(timezone.utc)          # 이번 회차 창(window) 시작 — 이후 발간 보고서는 '신규' 표기
    end_utc = end_q.astimezone(timezone.utc)                    # 모니터링 기간 끝(경계 시각) — 실행 시각이 아니라 07:00/15:30 경계로 고정
    new_since_weekly = now_utc - timedelta(days=WEEKLY_LOOKBACK_DAYS)
    # 전체 기사 목록/사안 풀에는 '모니터링 기간(경계~경계)' 내 기사만 사용(누적 보고서는 별도 섹션에서만 노출)
    items_win = [x for x in items if new_since_daily <= x["dt"] <= end_utc]
    # 정부 동향 전용 풀: offtopic 주제필터·이슈풀 22개 컷 '이전'의 카타르 기사 전량(메이저 우선).
    #   제목만 보는 offtopic 필터가 카타르 정부 기사를 오제거하거나 이슈풀 상한에 밀려도,
    #   정부 동향 추출은 항상 원본 카타르 기사를 보게 됨(정부 동향 누락 방지의 근본 처리).
    gov_pool = _qatar_gov_pool(items_win)
    # 전체 기사 목록·이슈풀에서 '중동 정세 무관' 기사를 AI로 제거(실패 시 스킵 → 발행은 그대로).
    _off = gemini_offtopic_links(items_win, label_ko)
    if _off:
        _no = len(items_win); items_win = [x for x in items_win if x.get("link") not in _off]
        print(f"[info] offtopic filter(daily): {_no} → {len(items_win)} (dropped {_no - len(items_win)})")
    items_win = _resolve_items_links(items_win)   # 이슈 관련보도·기사목록 링크를 실제 원문 URL로 승격(예산·캐시 내)
    pool = build_issue_pool(items_win)
    issues = _issues_with_selfcheck(pool, label_ko)
    gov_ko = gemini_qatar_gov(gov_pool or pool, label_ko)
    gov_ko = _gov_safety_net(issues, gov_ko, pool)   # 이슈에 잡힌 카타르 정부 행보는 정부동향에도 반드시 반영
    # ── 팩트 정합성 검증(A/B/C): 근거 없는 문장 제거·정부동향 링크 재바인딩. 실패해도 발행은 그대로 ──
    try:
        issues = verify_issues(issues, pool)
        gov_ko = verify_gov(gov_ko, (gov_pool or []) + pool)   # gov 링크가 gov_pool·pool 어느 쪽이든 검증되도록 합집합
    except Exception as ex:
        print(f"[warn] fact-verification skipped(daily): {ex}")
    gov_ko = _dedup_gov(gov_ko)   # 같은 사안이 여러 불릿으로 갈린 중복 병합(검증 후 최종 정리)
    gov_ko = _gov_sanity_filter(gov_ko)   # 카타르 주체·행위 없는 추측/파편 불릿 결정론적 제거
    try:                                  # 아랍어 매체 링크만 붙은 불릿에 영문 출처 보강(영문판 독자용)
        gov_ko = _gov_ensure_en_link(gov_ko, (gov_pool or []) + pool)
    except Exception as ex:
        print(f"[warn] gov EN-link backfill skipped(daily): {ex}")
    gov_ko = _resolve_gov_links(gov_ko)   # 관련보도 링크를 구글뉴스 래퍼 → 실제 원문 URL로 승격(가능한 것만)
    flat = None if issues else gemini_flat(pool, label_ko)
    reports = _merge_reports(items, now_utc)
    os.makedirs("archive", exist_ok=True)
    slot_dt, ampm = _slot_of(now_q)
    dno = _daily_no(slot_dt)
    ymd = slot_dt.strftime('%Y%m%d')
    # 타임라인 자동 후보 추출(검증 게이트) — 매 회차 실행, timeline_candidates.json에 적재(사람 확인 후 TIMELINE 확정).
    try:
        merge_timeline_candidates(gemini_timeline_candidates(pool, label_ko), f"{ymd}-{ampm}")
    except Exception as ex:
        print(f"[warn] timeline candidate step failed: {ex}")
    is_weekly = (ampm == "0700" and slot_dt.weekday() == WEEKLY_WEEKDAY and dno is not None)
    wno = _weekly_no(slot_dt.date()) if is_weekly else None

    # 모니터링 일시는 실제 실행 분이 아니라 정규 슬롯 시각(07:00/15:30)으로 표기(늦게 실행돼도 일관).
    globals()["UPDATED_TIME_OVERRIDE"] = "07:00" if ampm == "0700" else "15:30"

    def daily_fname(lang): return f"d-{ymd}-{ampm}-{lang}.html"
    def weekly_fname(lang): return f"w-{ymd}-{lang}.html"
    def home_url(lang): return SITE_BASE if lang == "ko" else f"{SITE_BASE}{lang}.html"
    def main_out(lang): return "index.html" if lang == "ko" else f"{lang}.html"

    # 주간 데이터(1회 수집·요약 후 언어별 번역)
    if is_weekly:
        wk_from = (now_q - timedelta(days=WEEKLY_LOOKBACK_DAYS)).strftime("%m/%d")
        wlabel_ko = f"지난주 종합 · {wk_from} ~ {now_q.strftime('%m/%d')} (카타르시간)"
        witems = collect(now_utc - timedelta(days=WEEKLY_LOOKBACK_DAYS), now_utc, when_days=WEEKLY_LOOKBACK_DAYS + 1)
        witems = filter_minor(witems)
        gov_wk_pool = _qatar_gov_pool(witems)              # 정부 동향 전용: offtopic 필터 이전 카타르 기사 전량
        _woff = gemini_offtopic_links(witems, wlabel_ko)   # 주간도 동일 AI 주제 필터(실패 시 스킵)
        if _woff:
            _wno = len(witems); witems = [x for x in witems if x.get("link") not in _woff]
            print(f"[info] offtopic filter(weekly): {_wno} → {len(witems)} (dropped {_wno - len(witems)})")
        witems = _resolve_items_links(witems)   # 주간 이슈·기사목록 링크도 실제 원문 URL로 승격(공용 예산 내)
        wpool = build_issue_pool(witems)
        wissues = _issues_with_selfcheck(wpool, wlabel_ko, weekly=True)
        gov_wk_ko = gemini_qatar_gov(gov_wk_pool or wpool, wlabel_ko)
        gov_wk_ko = _gov_safety_net(wissues, gov_wk_ko, wpool)
        try:
            wissues = verify_issues(wissues, wpool)
            gov_wk_ko = verify_gov(gov_wk_ko, (gov_wk_pool or []) + wpool)
        except Exception as ex:
            print(f"[warn] fact-verification skipped(weekly): {ex}")
        gov_wk_ko = _dedup_gov(gov_wk_ko)   # 주간 정부 동향도 동일 사안 중복 병합
        gov_wk_ko = _gov_sanity_filter(gov_wk_ko)   # 주간도 주체·행위 없는 추측/파편 불릿 제거
        try:                                        # 주간도 동일 — 영문 출처 없는 불릿에 영문 링크 보강
            gov_wk_ko = _gov_ensure_en_link(gov_wk_ko, (gov_wk_pool or []) + wpool)
        except Exception as ex:
            print(f"[warn] gov EN-link backfill skipped(weekly): {ex}")
        gov_wk_ko = _resolve_gov_links(gov_wk_ko)   # 주간 정부동향 링크도 실제 원문 URL로 승격
        wflat = None if wissues else gemini_flat(wpool, wlabel_ko)
        wreports = _merge_reports(witems, now_utc)
        witems_win = [x for x in witems if x["dt"] >= new_since_weekly]

    # 아카이브 파일 목록(기존 전부 보관 + 이번 생성분 3개 언어)
    files = {f for f in os.listdir("archive") if f.endswith(".html")}
    for lang in LANGS:
        files.add(daily_fname(lang))
        if is_weekly:
            files.add(weekly_fname(lang))
    # 정식 호수(제N호)가 매겨진 회차만 콤보박스에 노출 — 정식 발행(제1호) 이전의 '시범' 스냅샷은 목록에서 제외
    metas = [(m, f) for f in files for m in [_archive_meta(f)] if m and m.get("no") is not None]

    # 회차 이동 콤보박스용 매니페스트 — 각 페이지가 이 파일을 불러와 드롭다운을 동적 구성.
    #   매니페스트에는 '최근 ARCHIVE_MANIFEST_DAYS일'만 담아 파일 크기·첫 로딩을 가볍게 유지.
    #   그 이전 회차의 파일은 삭제·이동하지 않고 그대로 보존하며, '전체 회차' 페이지(archive/all.html)에서 열람.
    _recent_cut = now_utc - timedelta(days=ARCHIVE_MANIFEST_DAYS)
    metas_recent = [(m, f) for (m, f) in metas if m["dt"] >= _recent_cut]
    _manifest = {
        "home": {l: home_url(l) for l in LANGS},
        "latest_daily": {l: daily_fname(l) for l in LANGS},
        "issues": [
            {"lang": m["lang"], "kind": m["kind"], "no": m["no"],
             "dt": m["dt"].isoformat(), "label": _archive_label_text(m, LANG[m["lang"]]), "file": f}
            for (m, f) in metas_recent
        ],
    }
    with open("archive/manifest.json", "w", encoding="utf-8") as _mf:
        json.dump(_manifest, _mf, ensure_ascii=False)
    _write_all_editions(metas)   # 전체 회차 색인(과거분 포함) — 파일은 전부 보존

    nav = {l: home_url(l) for l in LANGS}
    for lang in LANGS:
        L = LANG[lang]
        win_label = f"{L['win_' + win_slot]} ({L['tz']})"
        issue_label = L["daily_no"].format(n=dno) if dno else L["daily_demo"]
        iss_l = translate_issues(issues, lang) if issues else None
        gov_l = translate_gov(gov_ko, lang)

        cur = daily_fname(lang)
        # 드롭다운(무JS 폴백 포함)에는 최근 ARCHIVE_MANIFEST_DAYS일만 — 그 이전은 '전체 회차' 페이지로.
        lm = [(m, f) for (m, f) in metas if m["lang"] == lang and f != cur and m["dt"] >= _recent_cut]
        lm.sort(key=lambda mf: mf[0]["dt"], reverse=True)
        archive_list = [(m["kind"], _archive_label_text(m, L), f) for (m, f) in lm]

        weekly_inline = None
        if is_weekly:
            wfn = weekly_fname(lang)
            wiss_l = translate_issues(wissues, lang) if wissues else None
            # 주간 모니터링 기간: 시작(지난 일요일 07:00) ~ 종료(당일 일요일 07:00) 전체 일시 표기(연도는 시작에만)
            _ws = now_q - timedelta(days=WEEKLY_LOOKBACK_DAYS)
            _wds = L["wdays"]
            wwin = (f"{_ws.year}. {_ws.month}. {_ws.day}.({_wds[_ws.weekday()]}) 07:00"
                    f" ~ {now_q.month}. {now_q.day}.({_wds[now_q.weekday()]}) 07:00"
                    f" ({L['tz']})")
            whtml = render(witems_win, wwin, wiss_l, wflat, issue_pool=wpool,
                           archive_list=archive_list, reports=wreports,
                           edition="weekly", lang=lang, nav=nav,
                           home_url=home_url(lang), new_since=new_since_weekly,
                           qatar_gov=translate_gov(gov_wk_ko, lang))
            with open(os.path.join("archive", wfn), "w", encoding="utf-8") as fh:
                fh.write(whtml)
            # 일요일(주간 발행일) 일일 페이지: 주간 내용을 끼워넣지 않고, 별도 주간 HTML로 가는 CTA 버튼만 노출
            # (일일 페이지는 다른 요일과 동일한 형식 유지. 주간 종합은 위 whtml=archive/w-....html로 별도 발행)
            weekly_inline = (
                f'<a class="wk-chip" href="{SITE_BASE}archive/{esc(wfn)}" '
                f'title="{esc(L["weekly_no"].format(n=wno))} · {esc(wwin)}">'
                f'{esc(L["wk_cta"])} →</a>')

        html = render(items_win, win_label, iss_l, flat, issue_pool=pool,
                      archive_list=archive_list, reports=reports,
                      edition="daily", weekly_inline=weekly_inline,
                      lang=lang, nav=nav, home_url=home_url(lang), new_since=new_since_daily,
                      weekly_from=None, qatar_gov=gov_l)
        with open(main_out(lang), "w", encoding="utf-8") as fh:
            fh.write(html)
        with open(os.path.join("archive", cur), "w", encoding="utf-8") as fh:
            fh.write(html)
        # 중동 전쟁 타임라인 독립 페이지(새 탭으로 열림)
        with open(f"timeline-{lang}.html", "w", encoding="utf-8") as fh:
            fh.write(render_timeline_page(lang))
        # 중동 전쟁 배경 및 추이(배경 분석) 페이지 — ko는 국문, en/ar는 라인 단위 자동 번역(국문 해시 캐시).
        # 번역 실패/LLM 미가동 시 해당 라인은 국문 유지(링크·구조는 정상). 실패해도 나머지 발행은 그대로.
        if _bg is not None:
            try:
                _now = datetime.now(TZ)
                _nstr = {
                    "ko": f"갱신 {_now.year}. {_now.month}. {_now.day}. {_now.hour:02d}:{_now.minute:02d} (도하 기준)",
                    "en": f"Updated {_now.year}-{_now.month:02d}-{_now.day:02d} {_now.hour:02d}:{_now.minute:02d} (Doha)",
                    "ar": f"آخر تحديث {_now.year}-{_now.month:02d}-{_now.day:02d} {_now.hour:02d}:{_now.minute:02d} (بتوقيت الدوحة)",
                }.get(lang, "")
                with open(f"background-{lang}.html", "w", encoding="utf-8") as fh:
                    fh.write(_bg.render_background_page(
                        entries=_timeline_entries(),
                        home=SITE_BASE,
                        timeline_url=f"{SITE_BASE}timeline-{lang}.html",
                        now_str=_nstr,
                        lang=lang,
                        translate=(_bg_translator() if lang != "ko" else None)))
                print(f"[info] background-{lang}.html generated")
            except Exception as ex:
                print(f"[warn] background page({lang}) failed: {ex}")

    mode = "issues" if issues else ("flat" if flat else "none")
    print(f"generated ko/en/ar · dno={dno} · window={label_ko} · items={len(items)} · summary={mode} · "
          f"weekly={'Y' if is_weekly else 'N'} · reports_total={len(reports)}")
    rep_srcs = {}
    for r in reports:
        rep_srcs[r.get("source", "?")] = rep_srcs.get(r.get("source", "?"), 0) + 1
    print("report sources:", sorted(rep_srcs.items(), key=lambda kv: -kv[1]))
    # 발행 성공 회차만 이력에 기록(급감 방어 기준값). 보류·실패 회차는 기록하지 않아 중앙값이 정상치를 유지.
    _save_run_history(_n0, now_utc)


def _merge_reports(items, now_utc):
    """이번 수집의 report 항목을 reports.json에 누적(dedupe·기간 정리·최신순)하고 목록 반환."""
    path = "reports.json"
    store = {}
    try:
        with open(path, encoding="utf-8") as f:
            for r in json.load(f):
                # 과거 느슨한 기준으로 저장된 뉴스성 항목은 재검증해 정리(발행처가 연구기관/컨설팅펌인 것만 유지)
                if not looks_report(r.get("title", ""), r.get("source", ""), r.get("shref", "")):
                    continue
                k = _report_key(r.get("link", ""))
                if k:
                    r.setdefault("added", r.get("dt"))   # 과거 항목엔 최초수집시각이 없으므로 발행일로 보정
                    store[k] = r
    except Exception:
        pass
    # 이번 회차 신규 보고서 후보 수집 → AI 2차 검증(심층 분석 vs 단순 뉴스)으로 걸러 등재
    # 같은 기사가 다른 구글뉴스 URL로 재수집되면 '신규'로 다시 잡혀 배지가 재부착되므로, 제목으로도 중복 차단.
    _existing_titles = {re.sub(r"\s+", "", (r.get("title") or "")).lower()[:80] for r in store.values()}
    _new = []
    for x in items:
        if not x.get("report"):
            continue
        # 기관 직접수집 등 report=True로만 들어온 항목도 통합 게이트로 재검증(첫 회차 노출까지 차단)
        if not looks_report(x.get("title", ""), x.get("source", ""), x.get("shref", "")):
            continue
        k = _report_key(x["link"])
        if k in store:
            continue
        _tk = re.sub(r"\s+", "", (x.get("title") or "")).lower()[:80]
        if _tk and _tk in _existing_titles:   # 이미 있는 제목(다른 URL 재수집) → 신규 재등재 안 함(배지 재부착 방지)
            continue
        _existing_titles.add(_tk)
        _new.append((k, x))
    _drop = _ai_filter_reports([{"title": x["title"], "source": x["source"]} for (_k, x) in _new])
    for _i, (k, x) in enumerate(_new):
        if _i in _drop:
            continue
        store[k] = {"title": x["title"], "link": x["link"], "source": x["source"],
                    "shref": x.get("shref", ""),
                    "dt": x["dt"].astimezone(timezone.utc).isoformat(),
                    "added": now_utc.astimezone(timezone.utc).isoformat(),   # 이번 회차에 처음 수집됨
                    "region": x.get("region", "overseas")}
    # 기간 정리(개전일 2/28 이후만 누적, 총 개수 상한 없음) + 발행일 정렬
    floor = REPORT_FLOOR_DATE
    out = []
    for r in store.values():
        try:
            d = datetime.fromisoformat(r["dt"])
            if d.tzinfo is None:
                d = d.replace(tzinfo=timezone.utc)
        except Exception:
            continue
        if d < floor:
            continue
        r2 = dict(r); r2["_dt"] = d
        out.append(r2)
    out.sort(key=lambda r: r["_dt"], reverse=True)
    # 동일 기사가 서로 다른 구글뉴스 링크로 중복 등재되는 것을 제목 기준으로 제거(최신 1건만 유지)
    _seen_t, _dedup = set(), []
    for r in out:
        _tk = re.sub(r"\s+", "", (r.get("title") or "")).lower()[:80]
        if _tk and _tk in _seen_t:
            continue
        _seen_t.add(_tk); _dedup.append(r)
    # 발행처 편중 완화 — 소스별 최신 REPORT_PER_SOURCE_MAX건만 유지(최신순 순서는 보존)
    _sc, _capped = {}, []
    for r in _dedup:
        s = r.get("source", "?")
        _sc[s] = _sc.get(s, 0) + 1
        if _sc[s] > REPORT_PER_SOURCE_MAX:
            continue
        _capped.append(r)
    out = _capped     # 총 보관 개수 상한 없음 — 하한(2/28) 이후 발행분 전부 누적
    with open(path, "w", encoding="utf-8") as f:
        json.dump([{k: v for k, v in r.items() if k != "_dt"} for r in out], f, ensure_ascii=False, indent=1)
    # render용: dt·added를 datetime으로
    for r in out:
        r["dt"] = r.pop("_dt")
        _a = r.get("added")
        if isinstance(_a, str):
            try:
                _ad = datetime.fromisoformat(_a)
                if _ad.tzinfo is None:
                    _ad = _ad.replace(tzinfo=timezone.utc)
                r["added"] = _ad
            except Exception:
                r["added"] = r["dt"]
        else:
            r["added"] = r.get("dt")
    return out


if __name__ == "__main__":
    main()
