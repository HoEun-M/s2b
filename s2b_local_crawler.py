# coding: utf-8
import argparse
import hashlib
import html
import json
import os
import random
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta
from urllib.parse import quote, urlencode

import requests
from bs4 import BeautifulSoup


KEYWORDS = [
    "코스웨어", "국어", "수학", "영어", "기초학력", "교과보충", "두드림",
    "코딩", "미래엔", "초코팝", "초코클래스", "달달", "비상교육 옥수수", "홈런", "스쿨런",
    "기출탭탭", "스마트올", "리딩앤", "자작자작", "클래스팅", "플랭", "수학대장",
    "지니아튜터", "천재교육", "천재교과서", "1HOUR", "토도수학", "토도한글", "토도영어",
    "에듀테크", "AI", "독해",
    "스쿨플랫", "매쓰플랫", "마타", "비상교육", "옥수수", "원아워", "지니아",
    "늘봄",
    # 도서관·기관이 구독하는 학습 서비스 (2026-12-29 추가). 제품 이름 + 도서관 공고에 쓰는 일반 표현.
    "밀크T", "밀크티", "리딩게이트", "Literacy Pro", "리터러시 프로", "EBS",
    "전자도서관", "전자자료", "전자콘텐츠", "온라인강좌", "온라인 강좌", "온라인강의", "온라인 강의", "온라인콘텐츠", "온라인 콘텐츠",
]
# S2B 검색은 계약명 부분 문자열 검색이라 상위어 한 번이면 하위어 결과가 전부 포함된다
# (누적 데이터 검증: 토도수학 176/177, 토도영어 27/27건이 수학/영어 검색으로도 수집됨).
# 아래는 키워드는 아니지만 여러 키워드를 한 번에 덮는 좁은 검색어. 매칭은 로컬에서 KEYWORDS로 판정한다.
EXTRA_SEARCH_TERMS = ["천재", "토도", "밀크", "리딩", "전자", "온라인"]
EXCLUDE_WORDS = [
    "거치대", "건설", "경연대회", "공사", "공연", "공책",
    "교구", "교재", "급식", "기기", "기자재", "기숙사",
    "기업", "논문", "노트", "노후", "대학", "대학교", "대회",
    "도서", "도서관", "도시", "로봇", "문화상품권", "보건실",
    "보드게임", "비품", "사회대", "사회복무요원", "샤워", "성인", "센서",
    "수리", "수학여행", "실험실", "안전", "어린이집", "연설대", "연필",
    "예술", "외국어", "외국어학교", "재료", "전자칠판", "화이트보드",
    "체험", "축제", "취업", "캠프", "콘센트릴", "키트", "특수학교",
    "특수학급", "페스타", "페스티벌", "폐기물", "폐수통", "폐시약", "학술",
    "해외학교", "행사", "현장체험", "하루 한장", "플라스크", "간식", "워크북",
    "준비물", "용역", "스탠드", "강사", "차량", "한국어", "다국어",
    "도화지", "박철완", "개정판", "제작", "다락원", "빠작", "뿌리",
    "박연수", "오리온", "마은정", "드림디포", "황정하", "기탄", "이유민",
    "손진현", "국어사전", "수학사랑",
    # 가전제품: 제품명에 "AI"가 붙어(AI 오브제컬렉션 냉장고, AI 무풍 에어컨, AI TV) 'AI' 검색에 걸려 들어온다 (2026-11-24 추가)
    "냉장고", "에어컨", "냉난방기", "TV", "텔레비전", "텔레비젼",
    "청소기", "세탁기", "건조기", "공기청정기", "가습기", "식기세척기", "제습기", "전자레인지", "정수기", "음식물처리기",
    # (선풍기는 넣지 않는다: "챗GPT로 만드는 아두이노 인공지능 코딩 선풍기" 같은 코딩 교구가 함께 빠진다)
]
# 도서관이 구독하는 전자자료 가운데 학습 서비스가 아닌 것: 전자책·오디오북·잡지·신문, 학술 자료, 영상(OTT·VOD)·음악·웹툰
LIBRARY_NON_LEARNING_WORDS = ["전자책", "오디오북", "잡지", "학술", "저널", "데이터베이스", "DB", "신문", "간행물", "논문", "스칼라", "스콜라", "article",
                              "국외", "해외", "OTT", "VOD", "웨이브", "스트리밍", "음악", "BGM", "웹툰", "보이스툰", "영화", "EBSCO", "전차책"]
ONLINE_LECTURE_PRODUCTION_WORDS = ["촬영", "스튜디오", "녹화", "개발", "장비", "강의용", "웹캠", "카메라", "화상기", "헤드셋", "연수", "강의실", "판서", "타블렛", "태블릿"]
# 특정 키워드로만 걸린 계약명에서 뺄 단어 (다른 키워드가 함께 매칭되면 그 키워드로 채택한다).
KEYWORD_EXCLUDES = {
    "비상교육": ["교과서", "문제집", "수세미", "3M"],
    "옥수수": ["교과서", "문제집", "수세미", "3M"],
    "비상교육 옥수수": ["교과서", "문제집", "수세미", "3M"],
    "홈런": ["홈런볼"],
    "마타": ["오토마타", "마타스튜디오"],
    # 도서관 전자자료 가운데 학습 서비스가 아닌 것(전자책·오디오북·전자잡지·학술 DB)과 전자도서관 시스템 관리 (2026-12-29)
    "전자도서관": LIBRARY_NON_LEARNING_WORDS + ["시스템", "솔루션", "유지보수", "유지관리", "홈페이지", "장비", "서버"],
    "전자자료": LIBRARY_NON_LEARNING_WORDS,
    "전자콘텐츠": LIBRARY_NON_LEARNING_WORDS,
    "온라인콘텐츠": LIBRARY_NON_LEARNING_WORDS,
    "온라인 콘텐츠": LIBRARY_NON_LEARNING_WORDS,
    # 온라인 강의를 사는 것이 아니라 찍는 것 (촬영 장비·스튜디오·콘텐츠 개발), 온라인강의용 웹캠·실물화상기, 교원 연수
    "온라인강좌": ONLINE_LECTURE_PRODUCTION_WORDS,
    "온라인 강좌": ONLINE_LECTURE_PRODUCTION_WORDS,
    "온라인강의": ONLINE_LECTURE_PRODUCTION_WORDS,
    "온라인 강의": ONLINE_LECTURE_PRODUCTION_WORDS,
    # "리터러시 프로그램"(AI 리터러시 프로그램 운영 등)은 Literacy Pro가 아니다
    "리터러시 프로": ["리터러시 프로그램"],
}
# 교육 시장과 무관해서 계약을 받지 않는 발주 기관 (기관명에 이 글자가 들어 있으면). 2026-11-24 목록 확인 후 추가.
#   - 연구소·중앙부처·기타 기관: AI 서버·연구용 모델·내부 업무 시스템 계약
#   - 예방교육·자료 제작 용역을 내는 기관
# 계약(학교장터 계약, 나라장터 계약)에만 쓴다. 입찰공고·발주계획은 그대로 받는다.
# 지자체(시·군·구)와 교육 관련 공공기관(교육개발원·교육학술정보원·EBS 등)은 넣지 않는다.
EXCLUDE_INSTITUTIONS = (
    "한국해양과학기술원", "사립학교교직원연금공단", "한국예술종합학교", "한국화학연구원", "소프트웨어정책연구소",
    "국가보안기술연구소", "국가녹색기술연구소", "국가청렴권익교육원", "테크노파크", "농촌인적자원개발센터",
    "인순이와좋은사람들", "국립낙동강생물자원관", "정보문화산업진흥원", "김해문화재단",
    "성평등가족부", "한국직업능력연구원", "한국교육환경보호원", "한국생명존중희망재단", "한국보건복지인재원",
    "경기도자원봉사센터", "한국조세재정연구원", "한국건강증진개발원", "춘천문화원",
)


def is_excluded_institution(institution):
    compact = re.sub(r"\s+", "", institution or "")
    return any(token in compact for token in EXCLUDE_INSTITUTIONS)


# 이 단어가 계약명에 하나라도 있어야 해당 키워드로 인정한다 (옥수수차·옥수수콘 같은 식품 계약 차단).
KEYWORD_REQUIRES = {
    "옥수수": ["비상", "프로그램", "에듀테크", "학습", "수학", "구독", "이용", "사용"],
    # EBS는 교재(만점왕·수능특강) 계약이 대부분이다. 온라인 서비스(EBS play+, 프리미엄 이용권 등)를 사는 것만 받는다 (2026-12-29)
    "EBS": ["play", "Play", "PLAY", "플레이", "구독", "이용권", "온라인", "프리미엄", "콘텐츠", "컨텐츠"],
    # 밀크티는 음료(카누 밀크티 등)가 같이 걸린다. 학습 서비스로 보이는 말이 있어야 받는다 (2026-12-29)
    "밀크티": ["천재", "학습", "초등", "중학", "구독", "이용권", "수강", "프로그램", "코스웨어", "AI"],
}
KEYWORD_EXCLUDES["EBS"] = ["뉴스", "EBSCO"]   # "EBS 뉴스콘텐츠 제공 계약", 학술 DB EBSCO

BASE_URL = "https://www.s2b.kr"
LIST_URL = BASE_URL + "/S2BNCustomer/tcmo001.do"

PAGE_DELAY_RANGE = (18.0, 35.0)
KEYWORD_DELAY_RANGE = (20.0, 45.0)
# requests 모드: CAPTCHA가 뜨면 한 번만 쉬었다 재시도하고, 그래도 막히면 실행을 접는다.
# (IP 단위 차단이라 여러 번 재시도해도 소용없고, 체크포인트 덕에 다음 실행이 이어받는다.)
CAPTCHA_RETRY_COUNT = 1
CAPTCHA_DELAY_RANGE = (600.0, 1800.0)
# 브라우저 모드: CAPTCHA를 사람이 풀 때까지 기다리는 최대 시간(초). 0이면 무제한. S2B_CAPTCHA_WAIT 환경변수로 덮어쓴다.
CAPTCHA_WAIT_SECONDS = float(os.environ.get("S2B_CAPTCHA_WAIT", "900"))
CAPTCHA_POLL_SECONDS = 5.0
# 알림: Windows 토스트 + 비프음은 기본, S2B_NOTIFY_WEBHOOK(슬랙/디스코드 등 incoming webhook URL)이 있으면 거기로도 보낸다.
NOTIFY_WEBHOOK_URL = os.environ.get("S2B_NOTIFY_WEBHOOK", "").strip()
MAX_PAGES_PER_KEYWORD = None
MAX_PAGES_BY_KEYWORD = {}
HEAVY_KEYWORD_COOLDOWN = {}
REGION_ALIASES = [
    ("서울특별시", "서울"), ("부산광역시", "부산"), ("대구광역시", "대구"), ("인천광역시", "인천"),
    ("광주광역시", "광주"), ("대전광역시", "대전"), ("울산광역시", "울산"), ("세종특별자치시", "세종"),
    ("경기도", "경기"), ("강원특별자치도", "강원"), ("강원도", "강원"),
    ("충청북도", "충북"), ("충청남도", "충남"), ("전북특별자치도", "전북"), ("전라북도", "전북"),
    ("전라남도", "전남"), ("경상북도", "경북"), ("경상남도", "경남"), ("제주특별자치도", "제주"),
    ("서울", "서울"), ("부산", "부산"), ("대구", "대구"), ("인천", "인천"), ("광주", "광주"),
    ("대전", "대전"), ("울산", "울산"), ("세종", "세종"), ("경기", "경기"), ("강원", "강원"),
    ("충북", "충북"), ("충남", "충남"), ("전북", "전북"), ("전남", "전남"), ("경북", "경북"),
    ("경남", "경남"), ("제주", "제주"),
]
SCHOOL_SUFFIXES = ("초등학교", "중학교", "고등학교", "특수학교", "각종학교")
ADDRESS_DISTRICT_PATTERN = re.compile(r"([가-힣]+(?:시|군|구))")
DISTRICT_SUPPORT_OFFICE_OVERRIDES = {
    ("강원", "속초시"): "강원특별자치도속초양양교육지원청",
    ("강원", "양양군"): "강원특별자치도속초양양교육지원청",
    ("경기", "구리시"): "경기도구리남양주교육지원청",
    ("경기", "남양주시"): "경기도구리남양주교육지원청",
    ("경기", "동두천시"): "경기도동두천양주교육지원청",
    ("경기", "양주시"): "경기도동두천양주교육지원청",
    ("경기", "안양시"): "경기도안양과천교육지원청",
    ("경기", "과천시"): "경기도안양과천교육지원청",
    ("경기", "군포시"): "경기도군포의왕교육지원청",
    ("경기", "의왕시"): "경기도군포의왕교육지원청",
    ("경기", "광주시"): "경기도광주하남교육지원청",
    ("경기", "하남시"): "경기도광주하남교육지원청",
    ("경기", "화성시"): "경기도화성오산교육지원청",
    ("경기", "오산시"): "경기도화성오산교육지원청",
    ("충남", "논산시"): "충청남도논산계룡교육지원청",
    ("충남", "계룡시"): "충청남도논산계룡교육지원청",
    ("충북", "괴산군"): "충청북도괴산증평교육지원청",
    ("충북", "증평군"): "충청북도괴산증평교육지원청",
    ("서울", "강남구"): "서울특별시강남서초교육지원청",
    ("서울", "서초구"): "서울특별시강남서초교육지원청",
    ("서울", "강동구"): "서울특별시강동송파교육지원청",
    ("서울", "송파구"): "서울특별시강동송파교육지원청",
    ("서울", "강서구"): "서울특별시강서양천교육지원청",
    ("서울", "양천구"): "서울특별시강서양천교육지원청",
    ("서울", "동작구"): "서울특별시동작관악교육지원청",
    ("서울", "관악구"): "서울특별시동작관악교육지원청",
    ("서울", "성동구"): "서울특별시성동광진교육지원청",
    ("서울", "광진구"): "서울특별시성동광진교육지원청",
    ("서울", "성북구"): "서울특별시성북강북교육지원청",
    ("서울", "강북구"): "서울특별시성북강북교육지원청",
    ("서울", "구로구"): "서울특별시남부교육지원청",
    ("서울", "금천구"): "서울특별시남부교육지원청",
    ("서울", "영등포구"): "서울특별시남부교육지원청",
    ("서울", "노원구"): "서울특별시북부교육지원청",
    ("서울", "도봉구"): "서울특별시북부교육지원청",
    ("서울", "동대문구"): "서울특별시동부교육지원청",
    ("서울", "중랑구"): "서울특별시동부교육지원청",
    ("서울", "마포구"): "서울특별시서부교육지원청",
    ("서울", "서대문구"): "서울특별시서부교육지원청",
    ("서울", "은평구"): "서울특별시서부교육지원청",
    ("서울", "용산구"): "서울특별시중부교육지원청",
    ("서울", "종로구"): "서울특별시중부교육지원청",
    ("서울", "중구"): "서울특별시중부교육지원청",
    ("대구", "수성구"): "대구광역시동부교육지원청",
    ("대구", "동구"): "대구광역시동부교육지원청",
    ("대구", "중구"): "대구광역시동부교육지원청",
    ("대구", "남구"): "대구광역시남부교육지원청",
    ("대구", "달서구"): "대구광역시남부교육지원청",
    ("대구", "북구"): "대구광역시서부교육지원청",
    ("대구", "서구"): "대구광역시서부교육지원청",
    ("대구", "달성군"): "대구광역시달성교육지원청",
    ("대구", "군위군"): "대구광역시군위교육지원청",
    ("인천", "연수구"): "인천광역시동부교육지원청",
    ("인천", "남동구"): "인천광역시동부교육지원청",
    ("인천", "부평구"): "인천광역시북부교육지원청",
    ("인천", "계양구"): "인천광역시북부교육지원청",
    ("인천", "미추홀구"): "인천광역시남부교육지원청",
    ("인천", "옹진군"): "인천광역시남부교육지원청",
    ("인천", "제물포구"): "인천광역시남부교육지원청",
    ("인천", "영종구"): "인천광역시남부교육지원청",
    ("인천", "서구"): "인천광역시서부교육지원청",
    ("인천", "서해구"): "인천광역시서부교육지원청",
    ("인천", "검단구"): "인천광역시서부교육지원청",
    ("인천", "강화군"): "인천광역시강화교육지원청",
    ("광주", "동구"): "광주광역시동부교육지원청",
    ("광주", "북구"): "광주광역시동부교육지원청",
    ("광주", "서구"): "광주광역시서부교육지원청",
    ("광주", "남구"): "광주광역시서부교육지원청",
    ("광주", "광산구"): "광주광역시서부교육지원청",
    ("부산", "서구"): "부산광역시서부교육지원청",
    ("부산", "중구"): "부산광역시서부교육지원청",
    ("부산", "영도구"): "부산광역시서부교육지원청",
    ("부산", "사하구"): "부산광역시서부교육지원청",
    ("부산", "남구"): "부산광역시남부교육지원청",
    ("부산", "동구"): "부산광역시남부교육지원청",
    ("부산", "부산진구"): "부산광역시남부교육지원청",
    ("부산", "북구"): "부산광역시북부교육지원청",
    ("부산", "사상구"): "부산광역시북부교육지원청",
    ("부산", "강서구"): "부산광역시북부교육지원청",
    ("부산", "동래구"): "부산광역시동래교육지원청",
    ("부산", "금정구"): "부산광역시동래교육지원청",
    ("부산", "연제구"): "부산광역시동래교육지원청",
    ("부산", "해운대구"): "부산광역시해운대교육지원청",
    ("부산", "수영구"): "부산광역시해운대교육지원청",
    ("부산", "기장군"): "부산광역시해운대교육지원청",
    ("대전", "동구"): "대전광역시동부교육지원청",
    ("대전", "중구"): "대전광역시동부교육지원청",
    ("대전", "대덕구"): "대전광역시동부교육지원청",
    ("대전", "서구"): "대전광역시서부교육지원청",
    ("대전", "유성구"): "대전광역시서부교육지원청",
    ("울산", "중구"): "울산광역시강북교육지원청",
    ("울산", "북구"): "울산광역시강북교육지원청",
    ("울산", "동구"): "울산광역시강북교육지원청",
    ("울산", "남구"): "울산광역시강남교육지원청",
    ("울산", "울주군"): "울산광역시강남교육지원청",
    ("세종", "세종시"): "세종특별자치시교육청",
}
REGION_DISTRICT_PREFIXES = {
    "경기": {"수원": "수원시", "성남": "성남시", "의정부": "의정부시", "안양": "안양시", "부천": "부천시", "광명": "광명시", "평택": "평택시", "동두천": "동두천시", "안산": "안산시", "고양": "고양시", "과천": "과천시", "구리": "구리시", "남양주": "남양주시", "오산": "오산시", "시흥": "시흥시", "군포": "군포시", "의왕": "의왕시", "하남": "하남시", "용인": "용인시", "파주": "파주시", "이천": "이천시", "안성": "안성시", "김포": "김포시", "화성": "화성시", "광주": "광주시", "양주": "양주시", "포천": "포천시", "여주": "여주시", "연천": "연천군", "가평": "가평군", "양평": "양평군"},
    "강원": {"춘천": "춘천시", "원주": "원주시", "강릉": "강릉시", "동해": "동해시", "태백": "태백시", "속초": "속초시", "삼척": "삼척시", "홍천": "홍천군", "횡성": "횡성군", "영월": "영월군", "평창": "평창군", "정선": "정선군", "철원": "철원군", "화천": "화천군", "양구": "양구군", "인제": "인제군", "고성": "고성군", "양양": "양양군"},
    "충북": {"청주": "청주시", "충주": "충주시", "제천": "제천시", "보은": "보은군", "옥천": "옥천군", "영동": "영동군", "증평": "증평군", "진천": "진천군", "괴산": "괴산군", "음성": "음성군", "단양": "단양군"},
    "충남": {"천안": "천안시", "공주": "공주시", "보령": "보령시", "아산": "아산시", "서산": "서산시", "논산": "논산시", "계룡": "계룡시", "당진": "당진시", "금산": "금산군", "부여": "부여군", "서천": "서천군", "청양": "청양군", "홍성": "홍성군", "예산": "예산군", "태안": "태안군"},
    "전북": {"전주": "전주시", "군산": "군산시", "익산": "익산시", "정읍": "정읍시", "남원": "남원시", "김제": "김제시", "완주": "완주군", "진안": "진안군", "무주": "무주군", "장수": "장수군", "임실": "임실군", "순창": "순창군", "고창": "고창군", "부안": "부안군"},
    "전남": {"목포": "목포시", "여수": "여수시", "순천": "순천시", "나주": "나주시", "광양": "광양시", "담양": "담양군", "곡성": "곡성군", "구례": "구례군", "고흥": "고흥군", "보성": "보성군", "화순": "화순군", "장흥": "장흥군", "강진": "강진군", "해남": "해남군", "영암": "영암군", "무안": "무안군", "함평": "함평군", "영광": "영광군", "장성": "장성군", "완도": "완도군", "진도": "진도군", "신안": "신안군"},
    "경북": {"포항": "포항시", "경주": "경주시", "김천": "김천시", "안동": "안동시", "구미": "구미시", "영주": "영주시", "영천": "영천시", "상주": "상주시", "문경": "문경시", "경산": "경산시", "의성": "의성군", "청송": "청송군", "영양": "영양군", "영덕": "영덕군", "청도": "청도군", "고령": "고령군", "성주": "성주군", "칠곡": "칠곡군", "예천": "예천군", "봉화": "봉화군", "울진": "울진군", "울릉": "울릉군"},
    "경남": {"창원": "창원시", "진주": "진주시", "통영": "통영시", "사천": "사천시", "김해": "김해시", "밀양": "밀양시", "거제": "거제시", "양산": "양산시", "의령": "의령군", "함안": "함안군", "창녕": "창녕군", "고성": "고성군", "남해": "남해군", "하동": "하동군", "산청": "산청군", "함양": "함양군", "거창": "거창군", "합천": "합천군"},
    "제주": {"제주": "제주시", "서귀포": "서귀포시"},
}
SCHOOL_LOOKUP_ALIASES = {
    "서울교대부설초등학교": "서울교육대학교부설초등학교",
    "서울교대부설초등학교서무과": "서울교육대학교부설초등학교",
    "강원대학교사범대부설고등학교": "강원대학교사범대학부설고등학교",
    "강원특별자치도교육청횡성여자고등학교": "횡성여자고등학교",
    "광주광일중학교": "광일중학교",
    "대구공업고등학교테크노폴리스캠퍼스": "대구공업고등학교테크노폴리스캠퍼스",
    "서울특별시교육청금호고등학교": "금호고등학교",
    "전북대사대부설고등학교": "전북대학교사범대학부설고등학교",
    "전주교육대전주부설초등학교": "전주교육대학교전주부설초등학교",
    "충북비지니스고등학교": "충북비즈니스고등학교",
}
SCHOOL_DISTRICT_OVERRIDES = {
    "서울성수초등학교": ("서울", "성동구"),
    "서울신가초등학교": ("서울", "송파구"),
    "서울교대부설초등학교": ("서울", "서초구"),
    "서울교육대학교부설초등학교": ("서울", "서초구"),
    "경북기계공업고등학교부설대구산업학교": ("대구", "달서구"),
    "남양동화중학교": ("경기", "남양주시"),
    "대구공업고등학교테크노폴리스캠퍼스": ("대구", "달성군"),
    "밀양세종고등학교": ("경남", "밀양시"),
    "여주세종초등학교": ("경기", "여주시"),
    "인천경연초중학교": ("인천", "서구"),
    "인천청호초중학교": ("인천", "서구"),
    "연동초등학교": ("부산", "연제구"),
    "전남금성초등학교": ("전남", "진도군"),
    "전남보성중학교": ("전남", "보성군"),
}
NEIS_SCHOOL_INFO_URL = "https://open.neis.go.kr/hub/schoolInfo"
_school_region_cache = {}

if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
    if os.path.basename(APP_DIR).lower() == "dist":
        APP_DIR = os.path.dirname(APP_DIR)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
CUMULATIVE_JSON_FILE = os.path.join(APP_DIR, "s2b_cumulative.json")
CUMULATIVE_HTML_FILE = os.path.join(APP_DIR, "s2b_cumulative.html")
INDEX_HTML_FILE = os.path.join(APP_DIR, "index.html")
SCHOOL_TYPE_MAPPING_FILE = os.path.join(APP_DIR, "school_type_mapping.json")
AUTO_GITHUB_UPLOAD = os.environ.get("S2B_AUTO_GITHUB", "1").lower() not in ("0", "false", "no", "off")
GITHUB_UPLOAD_FILES = ("s2b_cumulative.json", "s2b_cumulative.html", "index.html", "school_type_mapping.json", "supabase_setup.sql", "crawl_ledger.json", "g2b_cumulative.json", "g2b.html", "s2b_notices.json", "courseware_purchases.json", "courseware_purchases.csv")
HOLIDAY_API_KEY = "0ff126d5fe6324dc2b8b3b8ee7dc0ccdd9e7d2203962e065703c3c7b78ff4809"

# 수집 원장(키워드 x 기간별 완료 기록)과 페이지 단위 체크포인트.
# 긴 기간은 DEFAULT_CHUNK_DAYS 일 단위로 잘라 실행하고, 조각마다 원장에 기록한다.
LEDGER_FILE = os.path.join(APP_DIR, "crawl_ledger.json")
CHECKPOINT_DIR = os.path.join(APP_DIR, "outputs", "checkpoints")
DEFAULT_CHUNK_DAYS = 7
REQUEST_RETRY_DELAYS = (30.0, 120.0, 300.0)
STATUS_COMPLETE = "complete"
STATUS_PARTIAL = "partial"
STATUS_CAPTCHA = "captcha"
STATUS_ERROR = "error"
# 수집 방식. excel: 목록 화면에서는 숨겨졌지만 살아 있는 엑셀 내보내기(list03Excel)를 써서
# 검색어·조각당 요청 2건(전체 + estimate_kind=3)으로 전부 받는다. pages: 예전처럼 20건씩 페이지를 넘긴다.
# 엑셀 응답이 안 오면 자동으로 pages로 떨어진다. S2B_FETCH_MODE 환경변수로 exe에도 적용.
FETCH_MODE_EXCEL = "excel"
FETCH_MODE_PAGES = "pages"
DEFAULT_FETCH_MODE = os.environ.get("S2B_FETCH_MODE", FETCH_MODE_EXCEL).strip().lower() or FETCH_MODE_EXCEL
EXCEL_UNAVAILABLE = "excel_unavailable"
# 상세 링크의 forwardName은 estimate_kind가 3이면 view03_2, 아니면 view03_1 (목록 페이지 f_detail 로직).
# 엑셀에는 이 값이 없어서 estimate_kind=3 필터로 한 번 더 받아 두 집합을 나눈다.
LINK_KIND_FILTER = "3"


def normalize_date(value):
    text = (value or "").strip().replace("-", "").replace(".", "").replace("/", "")
    if not re.fullmatch(r"\d{8}", text):
        raise ValueError("날짜는 YYYYMMDD 또는 YYYY-MM-DD 형식으로 입력하세요: " + value)
    try:
        datetime.strptime(text, "%Y%m%d")
    except ValueError:
        raise ValueError("존재하지 않는 날짜입니다: " + value) from None
    return text


def display_date(value):
    if not value:
        return ""
    digits = normalize_date(value)
    return digits[:4] + "." + digits[4:6] + "." + digits[6:]


def get_date_range_from_user(args):
    date_from = args.date_from
    date_to = args.date_to
    if not date_from:
        date_from = input("검색 시작일(YYYYMMDD 또는 YYYY-MM-DD): ").strip()
    if not date_to:
        date_to = input("검색 종료일(YYYYMMDD 또는 YYYY-MM-DD, 엔터=시작일과 같음): ").strip() or date_from

    date_from = normalize_date(date_from)
    date_to = normalize_date(date_to)
    if date_from > date_to:
        raise ValueError("검색 시작일이 종료일보다 늦습니다.")
    return date_from, date_to


def detail_url(tender_num, estimate_kind):
    forward = "view03_2" if str(estimate_kind) == LINK_KIND_FILTER else "view03_1"
    return LIST_URL + "?forwardName=" + forward + "&tender_num=" + tender_num + "&excelSection=N"


def make_detail_url(href_raw):
    match = re.search(r"f_detail\('([^']+)',\s*'([^']+)'\)", href_raw)
    if match:
        return detail_url(match.group(1), match.group(2))
    return ""


def build_search_body(keyword, date_from, date_to, page=1, excel=False, estimate_kind=""):
    # S2B 목록/엑셀 검색 폼. 서버가 EUC-KR이라 한글은 EUC-KR로 퍼센트 인코딩한다.
    # 2026-11-12~13 무렵부터 S2B 계약명 검색이 "포함"이 아니라 "~로 시작"으로만 찾는다
    # ('AI'로 11/3~11/9를 찾으면 648건 -> 91건, 91건 모두 계약명이 AI로 시작).
    # 앞에 %를 붙이면 다시 계약명 중간에 들어간 것까지 찾는다 ('%AI' 674건, 2026-11-20 확인).
    if keyword and not keyword.startswith("%"):
        keyword = "%" + keyword
    return (
        "forwardName=" + ("list03Excel" if excel else "list03") + "&pageNo=" + str(page) +
        "&tender_num=&tender_step_code=&page_flag="
        "&excelSection=" + ("Y" if excel else "N") + "&process_yn=Y&search_yn=Y&tender_sep1=1"
        "&tender_name=" + quote(keyword.encode("euc-kr")) + "&company_name_s=&tender_sep2=2"
        "&tender_date_start=" + date_from + "&tender_date_end=" + date_to +
        "&tender_item=&estimate_kind=" + str(estimate_kind) + "&areaKind=" + quote("전국".encode("euc-kr"))
    ).encode("ascii")


def new_session():
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "keep-alive",
        "Referer": LIST_URL + "?forwardName=list03",
        "Content-Type": "application/x-www-form-urlencoded",
        "Origin": BASE_URL,
    })
    return session


def decode_response(html_bytes):
    try:
        return html_bytes.decode("euc-kr", errors="replace")
    except Exception:
        return html_bytes.decode("utf-8", errors="replace")


def is_captcha(html_bytes):
    text = decode_response(html_bytes)
    return "Anti Web Crawling" in text or "captchaImg" in text


def sleep_random(delay_range, label="wait"):
    seconds = random.uniform(*delay_range)
    print("    " + label + ": " + str(round(seconds, 1)) + "s")
    time.sleep(seconds)


TOAST_SCRIPT = r"""
param([string]$Title, [string]$Message)
try {
  [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
  $xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
  $nodes = $xml.GetElementsByTagName('text')
  $nodes.Item(0).AppendChild($xml.CreateTextNode($Title)) | Out-Null
  $nodes.Item(1).AppendChild($xml.CreateTextNode($Message)) | Out-Null
  $appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
  [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
} catch { }
"""


def notify(title, message):
    # 사람이 자리에 없을 수 있으니 콘솔 + Windows 토스트 + 비프음 + (설정 시) 웹훅으로 알린다. 전부 실패해도 수집은 계속.
    print("    [notify] " + title + " - " + message)
    if sys.platform == "win32":
        try:
            import tempfile
            script = tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False, encoding="utf-8-sig")
            script.write(TOAST_SCRIPT)
            script.close()
            subprocess.Popen(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script.name, "-Title", title, "-Message", message],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception as exc:
            print("    [notify] toast failed: " + str(exc))
        try:
            import winsound
            for _ in range(3):
                winsound.Beep(1200, 250)
                time.sleep(0.15)
        except Exception:
            pass
    if NOTIFY_WEBHOOK_URL:
        try:
            requests.post(NOTIFY_WEBHOOK_URL, json={"text": "[S2B 크롤러] " + title + "\n" + message, "content": "[S2B 크롤러] " + title + "\n" + message}, timeout=10)
        except Exception as exc:
            print("    [notify] webhook failed: " + str(exc))


def validate_delay_range(min_seconds, max_seconds, option_name):
    if min_seconds < 0 or max_seconds < 0:
        raise ValueError(option_name + " must be 0 or greater.")
    if min_seconds > max_seconds:
        raise ValueError(option_name + " min must be less than or equal to max.")
    return (float(min_seconds), float(max_seconds))


# 유형 키워드("프로그램"·"두드림"·"연수"·"학력진단" 등)가 함께 있어도 교육 제품 구매가 아닌 계약 (2026-12-09).
# 버스·연수시설·복합기 임차, 클라우드 서비스(인프라) 임차, 시집·책 출간, 시험 부정행위 방지 물품·보안장비(전파탐지기 등).
# 플랫폼 구축 사업에 딸린 개인정보영향평가 용역도 뺀다.
# 학교장터·나라장터 모든 종류(계약·입찰공고·낙찰·발주계획)에 쓴다.
ALWAYS_EXCLUDE_RE = re.compile(
    r"(?<!메타)버스 ?(임차|임대|대여|계약)|전세 ?버스|(통학|통근|관광|셔틀) ?버스"
    r"|(시설|세미나실|연수원|강의실|회의실|복합기|복사기) ?(\([^)]*\))? ?임차|연수 ?(\d+기)? ?임차"
    r"|클라우드 ?서비스 ?임차"
    r"|시집|출간"
    r"|부정 ?행위|보안 ?장비|전파 ?탐지|탐지기|탐지 ?장비"
    r"|개인정보 ?영향 ?평가")


# 도서관이 구독하는 학습 서비스 (2026-12-29). 제외어 "도서"·"도서관"은 도서 구입·도서관 시설 계약을 빼려고 둔 것인데,
# "○○도서관 온라인 학습 콘텐츠(밀크T) 구독", "전자도서관 전자자료(온라인강좌) 구독 용역"까지 같이 빠진다.
# 도서관 건으로 보이고(LIBRARY_CONTEXT_RE: 도서관, 또는 도서관·교육문화관이 쓰는 전자자료·온라인 콘텐츠) 학습 서비스 표현이 있으면 "도서관"과 "용역"은 제외어로 보지 않는다 (나머지 제외어는 그대로).
# 강사·업체가 와서 하는 프로그램 운영(운영 용역·위탁·강사)은 그대로 제외한다.
#   - 분명한 표현(제품 이름, 온라인 강좌·학습 콘텐츠·어학 등)은 그것만으로 인정하고,
#   - 두루뭉술한 표현(전자자료·전자콘텐츠·온라인 콘텐츠·구독형, 영어 ○○ 프로그램·구독)은
#     전자책·오디오북·잡지·학술 자료·OTT·음악(LIBRARY_NON_LEARNING_WORDS)이 아닐 때만 인정한다.
LIBRARY_CONTEXT_RE = re.compile(r"도서관|전자 ?자료|전자 ?(콘텐츠|컨텐츠)|온라인 ?(콘텐츠|컨텐츠)")
LIBRARY_OPERATED_RE = re.compile(r"운영 ?용역|위탁|강사")
LIBRARY_LEARNING_RE = re.compile(
    r"밀크 ?T|밀크티|리딩게이트|Reading ?Gate|리딩앤|스마트올|Literacy ?Pro|리터러시 ?프로(?!그램)|(?<![A-Za-z])EBS(?!CO)|홈런|코스웨어|에듀테크"
    r"|온라인 ?(강좌|강의|학습|교육)|이러닝|e-?러닝|학습 ?(콘텐츠|컨텐츠|콘덴츠|서비스|프로그램|플랫폼)|어학", re.I)
LIBRARY_GENERIC_RE = re.compile(
    r"전자 ?자료|전자 ?(콘텐츠|컨텐츠)|온라인 ?(콘텐츠|컨텐츠)|구독형"
    r"|(영어|리딩|문해력).{0,12}(프로그램|서비스|콘텐츠|컨텐츠|플랫폼|진단|구독|이용권)")
LIBRARY_NON_LEARNING_RE = re.compile(
    "|".join(re.escape(word) for word in LIBRARY_NON_LEARNING_WORDS if word != "DB") + r"|(?<![A-Za-z])DB(?![A-Za-z])", re.I)


# 방과후학교·늘봄학교 프로그램을 강사·업체에 맡기는 운영 용역 (2026-12-29). 나라장터 입찰공고·발주계획·낙찰의 절반이 이것이라 받지 않는다.
#   "2027학년도 ○○초 늘봄학교 프로그램 위탁운영 용역", "방과후학교 원어민영어교실 프로그램 위탁운영 용역",
#   "늘봄학교(초등방과후 도담도담) 프로그램 운영 위탁기관 선정"
# 코스웨어·온라인 학습·구독처럼 제품을 사는 것이 분명하면 남기고, 운영 물품·교구 구입도 남긴다.
# 공고(나라장터 입찰공고·발주계획·낙찰, 학교장터 입찰공고·발주계획)에만 쓴다. 계약은 기존 계약 규칙(프로그램 운영 위탁 제외 등)이 따로 본다
# — 계약에 쓰면 "늘봄 특화프로그램운영 아이스크림홈런 계약" 같은 코스웨어 구매가 같이 빠진다.
AFTERSCHOOL_RE = re.compile(r"방과 ?후|늘봄")
AFTERSCHOOL_OPERATE_RE = re.compile(r"용역|위탁|(업체|기관) ?선정|운영(?!.{0,12}(물품|용품|재료|교구|교재|자료|비품|기자재|구입|구매))")
AFTERSCHOOL_KEEP_RE = re.compile(r"코스웨어|에듀테크|플랫폼|온라인|구독|이용권|라이선스|라이센스|소프트웨어|콘텐츠|컨텐츠")


def is_afterschool_service(name):
    text = name or ""
    return bool(AFTERSCHOOL_RE.search(text) and AFTERSCHOOL_OPERATE_RE.search(text) and not AFTERSCHOOL_KEEP_RE.search(text))


def is_library_learning(name):
    text = name or ""
    if LIBRARY_LEARNING_RE.search(text):
        return True
    return bool(LIBRARY_GENERIC_RE.search(text)) and not LIBRARY_NON_LEARNING_RE.search(text)


def is_excluded_contract_name(contract_name):
    text = contract_name or ""
    exclude_text = text
    if LIBRARY_CONTEXT_RE.search(text) and is_library_learning(text) and not LIBRARY_OPERATED_RE.search(text):
        exclude_text = text.replace("도서관", " ").replace("용역", " ")
    if any(exclude in exclude_text for exclude in EXCLUDE_WORDS):
        return True
    if ALWAYS_EXCLUDE_RE.search(text):
        return True
    matched = [keyword for keyword in KEYWORDS if keyword in text]
    return bool(matched) and all(keyword_blocked(keyword, text) for keyword in matched)


def keyword_blocked(keyword, text):
    # 이 키워드로는 인정하지 않는 계약명인지 (KEYWORD_EXCLUDES의 낱말이 있거나 KEYWORD_REQUIRES의 낱말이 하나도 없다)
    if any(word in text for word in KEYWORD_EXCLUDES.get(keyword, ())):
        return True
    required = KEYWORD_REQUIRES.get(keyword)
    return bool(required) and not any(word in text for word in required)


def parse_page(html_bytes):
    soup = BeautifulSoup(decode_response(html_bytes), "lxml")
    tables = [table for table in soup.find_all("table") if "td_dark_line" in (table.get("class") or [])]
    if not tables:
        return [], False

    data_table = max(tables, key=lambda table: len(table.find_all("tr")))
    rows = data_table.find_all("tr")
    records = []
    i = 0
    while i < len(rows):
        cols1 = rows[i].find_all("td")
        if not cols1 or cols1[0].get_text(strip=True) in ("", "NO"):
            i += 1
            continue
        if len(cols1) < 5:
            i += 1
            continue

        contract_name = cols1[3].get_text(" ", strip=True)
        contract_no = cols1[2].get_text(strip=True)
        amount = cols1[4].get_text(strip=True)
        counterpart = cols1[5].get_text(strip=True) if len(cols1) > 5 else ""

        link = ""
        a_tag = cols1[3].find("a")
        if a_tag:
            link = make_detail_url(a_tag.get("href", "") or "")

        institution = ""
        contract_date = ""
        if i + 1 < len(rows):
            cols2 = rows[i + 1].find_all("td")
            if cols2 and len(cols2) >= 4:
                institution = cols2[1].get_text(strip=True)
                contract_date = cols2[3].get_text(strip=True)
            i += 2
        else:
            i += 1

        records.append({
            "계약명": contract_name,
            "계약번호": contract_no,
            "계약기관": institution,
            "계약대상자": counterpart,
            "금액": amount,
            "계약체결일": contract_date,
            "링크": link,
        })
    return records, len(records) > 0


def plan_search_terms(keywords):
    # 요청 키워드를 최소 검색어 집합으로 묶는다 (greedy set cover).
    # 반환: [(search_term, [covered keywords...]), ...] — 키워드 순서를 최대한 유지.
    keywords = list(keywords)
    candidates = list(keywords) + [term for term in EXTRA_SEARCH_TERMS if term not in keywords]
    covers = {term: [keyword for keyword in keywords if term in keyword] for term in candidates}
    covers = {term: found for term, found in covers.items() if found}
    remaining = set(keywords)
    plan = []
    while remaining:
        best = None
        for term in candidates:
            if term not in covers:
                continue
            gain = [keyword for keyword in covers[term] if keyword in remaining]
            if not gain:
                continue
            # 더 많이 덮는 검색어 우선, 같으면 키워드 자체 > 추가 검색어, 그다음 등록 순서
            score = (len(gain), term in keywords)
            if best is None or score > best[0]:
                best = (score, term, gain)
        _, term, gain = best
        plan.append((term, [keyword for keyword in keywords if keyword in covers[term]]))
        remaining -= set(gain)
    order = {keyword: index for index, keyword in enumerate(keywords)}
    plan.sort(key=lambda item: min(order[keyword] for keyword in item[1]))
    return plan


def tag_keywords(contract_name):
    # 인정하지 않는 키워드(홈런볼의 "홈런", 음료 밀크티, "리터러시 프로그램"의 "리터러시 프로" 등)는 태그로 붙이지 않는다 (2026-12-29)
    return [keyword for keyword in KEYWORDS if keyword in contract_name and not keyword_blocked(keyword, contract_name)]


def filter_records(records, covers, backfill_terms=None):
    # covers: 이 검색어가 담당하는 키워드들. 그중 하나라도 계약명에 있어야 채택하고,
    # 매칭키워드 태그는 계약명에 들어 있는 모든 KEYWORDS로 붙인다.
    if isinstance(covers, str):
        covers = [covers]
    kept = []
    for record in records:
        name = record["계약명"]
        if not any(keyword in name for keyword in covers):
            continue
        if is_excluded_institution(record.get("계약기관", "")):
            continue
        if backfill_terms:
            if not any(term in name for term in backfill_terms):
                continue
        elif is_excluded_contract_name(name) or is_irrelevant_uncategorized(name, record.get("계약대상자", ""), institution=record.get("계약기관", "")):
            continue
        tagged = dict(record)
        tagged["매칭키워드"] = tag_keywords(name) or list(covers)
        kept.append(tagged)
    return kept


# ---------------------------------------------------------------------------
# 기간 분할 / 수집 원장 / 체크포인트
# ---------------------------------------------------------------------------

def period_days(date_from, date_to):
    start = datetime.strptime(date_from, "%Y%m%d")
    end = datetime.strptime(date_to, "%Y%m%d")
    days = []
    while start <= end:
        days.append(start.strftime("%Y%m%d"))
        start += timedelta(days=1)
    return days


def split_period(date_from, date_to, chunk_days=DEFAULT_CHUNK_DAYS):
    if not chunk_days or chunk_days < 1:
        return [(date_from, date_to)]
    start = datetime.strptime(date_from, "%Y%m%d")
    end = datetime.strptime(date_to, "%Y%m%d")
    chunks = []
    while start <= end:
        stop = min(start + timedelta(days=chunk_days - 1), end)
        chunks.append((start.strftime("%Y%m%d"), stop.strftime("%Y%m%d")))
        start = stop + timedelta(days=1)
    return chunks


def job_kind(backfill_terms=None, search_prefix=None):
    # 일반 수집만 커버리지로 인정한다. 백필/접두어 검색은 필터가 달라 별도 종류로 기록.
    if search_prefix:
        return "prefix:" + search_prefix
    if backfill_terms:
        return "backfill:" + ",".join(backfill_terms)
    return "normal"


def load_ledger():
    if not os.path.exists(LEDGER_FILE):
        return {"entries": []}
    try:
        with open(LEDGER_FILE, "r", encoding="utf-8-sig") as file:
            ledger = json.load(file)
        ledger.setdefault("entries", [])
        return ledger
    except Exception as exc:
        print("[ledger] 원장 파일을 읽지 못했습니다. 새로 시작합니다: " + str(exc))
        return {"entries": []}


def save_ledger(ledger):
    ledger["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    ledger["entries"].sort(key=lambda row: (row.get("search_term", ""), row.get("from", ""), row.get("to", "")))
    with open(LEDGER_FILE, "w", encoding="utf-8") as file:
        json.dump(ledger, file, ensure_ascii=False, indent=2)


def record_ledger(search_term, date_from, date_to, status, pages, records, kind="normal", mode="requests", note=""):
    ledger = load_ledger()
    entry = {
        "search_term": search_term,
        "kind": kind,
        "from": date_from,
        "to": date_to,
        "status": status,
        "pages": pages,
        "records": records,
        "mode": mode,
        "note": note,
        "finished_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    ledger["entries"] = [
        row for row in ledger["entries"]
        if not (row.get("search_term") == search_term and row.get("kind") == kind
                and row.get("from") == date_from and row.get("to") == date_to)
    ]
    ledger["entries"].append(entry)
    save_ledger(ledger)
    return entry


def covered_days(ledger, search_term, kind="normal"):
    days = set()
    for row in ledger.get("entries", []):
        if row.get("search_term") != search_term or row.get("kind", "normal") != kind:
            continue
        if row.get("status") != STATUS_COMPLETE:
            continue
        days.update(period_days(row["from"], row["to"]))
    return days


def is_covered(ledger, search_term, date_from, date_to, kind="normal"):
    return set(period_days(date_from, date_to)) <= covered_days(ledger, search_term, kind)


def merge_day_ranges(days):
    ordered = sorted(days)
    ranges = []
    for day in ordered:
        if ranges and (datetime.strptime(day, "%Y%m%d") - datetime.strptime(ranges[-1][1], "%Y%m%d")).days == 1:
            ranges[-1][1] = day
        else:
            ranges.append([day, day])
    return ranges


def print_coverage(keywords=None, kind="normal"):
    ledger = load_ledger()
    keywords = keywords or KEYWORDS
    width = max(len(keyword) for keyword in keywords)
    print("[coverage] 키워드별 수집 완료 기간 (" + kind + ")")
    if ledger.get("updated_at"):
        print("[coverage] 원장 갱신: " + ledger["updated_at"])
    for keyword in keywords:
        complete = merge_day_ranges(covered_days(ledger, keyword, kind))
        pending = [
            row for row in ledger.get("entries", [])
            if row.get("search_term") == keyword and row.get("kind", "normal") == kind
            and row.get("status") != STATUS_COMPLETE
        ]
        parts = ["완료 " + display_date(a) + ("~" + display_date(b) if a != b else "") for a, b in complete]
        for row in pending:
            label = display_date(row["from"]) + ("~" + display_date(row["to"]) if row["from"] != row["to"] else "")
            parts.append("미완 " + label + " (" + row.get("status", "?") + ", " + str(row.get("pages", 0)) + "p)")
        print("  " + keyword.ljust(width) + "  " + ("  ".join(parts) if parts else "-"))


def checkpoint_path(search_term, date_from, date_to, kind="normal"):
    safe_term = re.sub(r"[^0-9A-Za-z가-힣_-]+", "_", search_term).strip("_") or "keyword"
    safe_kind = re.sub(r"[^0-9A-Za-z가-힣_-]+", "_", kind).strip("_")
    return os.path.join(CHECKPOINT_DIR, safe_term + "_" + safe_kind + "_" + date_from + "_" + date_to + ".json")


def load_checkpoint(search_term, date_from, date_to, kind="normal"):
    path = checkpoint_path(search_term, date_from, date_to, kind)
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as file:
            checkpoint = json.load(file)
    except Exception as exc:
        print("    [checkpoint] 읽기 실패, 처음부터 다시 수집합니다: " + str(exc))
        return None
    checkpoint.setdefault("records", [])
    checkpoint.setdefault("next_page", 1)
    return checkpoint


def save_checkpoint(search_term, covers, date_from, date_to, kind, records, next_page, status):
    os.makedirs(CHECKPOINT_DIR, exist_ok=True)
    path = checkpoint_path(search_term, date_from, date_to, kind)
    payload = {
        "search_term": search_term,
        "covers": [covers] if isinstance(covers, str) else list(covers),
        "kind": kind,
        "from": date_from,
        "to": date_to,
        "next_page": next_page,
        "status": status,
        "records": records,
        "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False)
    os.replace(tmp_path, path)
    return path


def pending_checkpoint_results():
    # 이전 실행이 중간에 죽어 누적 파일에 합쳐지지 못한 완료 체크포인트를 되살린다.
    collected = []
    if not os.path.isdir(CHECKPOINT_DIR):
        return collected
    for name in sorted(os.listdir(CHECKPOINT_DIR)):
        if not name.endswith(".json"):
            continue
        path = os.path.join(CHECKPOINT_DIR, name)
        try:
            with open(path, "r", encoding="utf-8") as file:
                checkpoint = json.load(file)
        except Exception:
            continue
        if checkpoint.get("status") != STATUS_COMPLETE:
            continue
        collected.append(checkpoint_records(checkpoint))
    return collected


def checkpoint_records(checkpoint):
    # 체크포인트 레코드에 매칭키워드가 없으면(구버전 파일) 계약명으로 다시 판정한다.
    fallback = checkpoint.get("covers") or [checkpoint.get("match_keyword") or checkpoint.get("search_term", "")]
    records = []
    for record in checkpoint.get("records", []):
        if not record.get("매칭키워드"):
            record = dict(record)
            record["매칭키워드"] = tag_keywords(record.get("계약명", "")) or list(fallback)
        records.append(record)
    return records


def clear_completed_checkpoints():
    removed = 0
    if not os.path.isdir(CHECKPOINT_DIR):
        return removed
    for name in os.listdir(CHECKPOINT_DIR):
        if not name.endswith(".json"):
            continue
        path = os.path.join(CHECKPOINT_DIR, name)
        try:
            with open(path, "r", encoding="utf-8") as file:
                checkpoint = json.load(file)
        except Exception:
            continue
        if checkpoint.get("status") == STATUS_COMPLETE:
            os.remove(path)
            removed += 1
    return removed


def list_partial_checkpoints():
    rows = []
    if not os.path.isdir(CHECKPOINT_DIR):
        return rows
    for name in sorted(os.listdir(CHECKPOINT_DIR)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(CHECKPOINT_DIR, name), "r", encoding="utf-8") as file:
                checkpoint = json.load(file)
        except Exception:
            continue
        if checkpoint.get("status") != STATUS_COMPLETE:
            rows.append(checkpoint)
    return rows


def build_jobs(keywords, date_from, date_to, chunk_days=DEFAULT_CHUNK_DAYS, recrawl=False, kind="normal", search_prefix=""):
    # (기간 조각 x 검색어) 작업 목록. 검색어 하나가 여러 키워드를 덮으며,
    # 덮는 키워드가 전부 원장에 완료로 기록된 조각만 건너뛴다.
    ledger = load_ledger()
    chunks = split_period(date_from, date_to, chunk_days)
    plan = plan_search_terms(keywords)
    jobs = []
    skipped = []
    for chunk_from, chunk_to in chunks:
        for term, covers in plan:
            search_term = (search_prefix + " " + term) if search_prefix else term
            job = {
                "search_term": search_term,
                "covers": covers,
                "from": chunk_from,
                "to": chunk_to,
                "kind": kind,
            }
            if not recrawl and all(is_covered(ledger, keyword, chunk_from, chunk_to, kind) for keyword in covers):
                skipped.append(job)
            else:
                jobs.append(job)
    return jobs, skipped, chunks


def describe_plan(plan):
    parts = []
    for term, covers in plan:
        if covers == [term]:
            parts.append(term)
        else:
            parts.append(term + "→" + "+".join(covers))
    return parts


def print_job_plan(jobs, skipped, chunks, keywords):
    plan = plan_search_terms(keywords)
    print("[search terms] " + str(len(plan)) + "개 검색어로 " + str(len(keywords)) + "개 키워드 수집: " + ", ".join(describe_plan(plan)))
    print("[period chunks] " + str(len(chunks)) + "개: " + ", ".join(
        display_date(a) + ("~" + display_date(b) if a != b else "") for a, b in chunks))
    print("[jobs] " + str(len(jobs)) + "개 실행, " + str(len(skipped)) + "개는 원장에 완료 기록이 있어 건너뜀")
    if skipped:
        by_term = {}
        for job in skipped:
            by_term.setdefault(job["search_term"], []).append(job)
        for term, rows in by_term.items():
            print("  skip " + term + ": " + str(len(rows)) + "개 구간 (다시 수집하려면 --recrawl)")
    partial = list_partial_checkpoints()
    if partial:
        print("[checkpoint] 이어서 수집할 미완료 체크포인트 " + str(len(partial)) + "개")
    print("")


def merge_job_results(collected):
    # collected: [records, records, ...] (각 레코드에 매칭키워드 포함) -> 계약번호 기준 중복 제거 + 태그 합침
    seen = {}
    ordered = []
    for records in collected:
        for item in records:
            contract_no = item["계약번호"]
            tags = item.get("매칭키워드") or tag_keywords(item.get("계약명", ""))
            if contract_no not in seen:
                copied = dict(item)
                copied["매칭키워드"] = list(tags)
                seen[contract_no] = copied
                ordered.append(copied)
            else:
                existing = seen[contract_no]["매칭키워드"]
                existing.extend(tag for tag in tags if tag not in existing)
    return ordered


def is_excel_export(content, content_type=""):
    if "ms-excel" in (content_type or "").lower() or "spreadsheet" in (content_type or "").lower():
        return True
    head = content[:4000].lower()
    return b"<table" in head and "계약번호".encode("euc-kr") in content[:6000] and b"td_dark_line" not in head


def parse_excel_export(content):
    # list03Excel 응답: HTML 테이블을 .xls로 위장한 형식. 헤더:
    # NO, 계약구분, 거래구분, 계약번호, 계약명, 기관명, 견적요청/공고일, 계약일, 금액, 계약대상자
    soup = BeautifulSoup(decode_response(content), "lxml")
    records = []
    for row in soup.find_all("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in row.find_all("td")]
        if len(cells) < 10 or not cells[0].isdigit():
            continue
        records.append({
            "계약명": cells[4],
            "계약번호": cells[3],
            "계약기관": cells[5],
            "계약대상자": cells[9],
            "금액": cells[8],
            "계약체결일": cells[7],
            "링크": "",
            "계약구분": cells[1],
            "거래구분": cells[2],
            "공고일": cells[6],
        })
    return records


def post_with_retry(session, body, label):
    # 반환: (response, session). 네트워크 오류는 REQUEST_RETRY_DELAYS 간격으로 재시도, 끝내 실패하면 (None, session).
    for attempt, retry_delay in enumerate((0.0,) + REQUEST_RETRY_DELAYS):
        if retry_delay:
            print("    [retry] " + str(int(retry_delay)) + "초 후 재시도 (" + str(attempt) + "/" + str(len(REQUEST_RETRY_DELAYS)) + ")")
            time.sleep(retry_delay)
            session = new_session()
        try:
            response = session.post(LIST_URL, data=body, timeout=120)
            response.raise_for_status()
            return response, session
        except requests.RequestException as exc:
            print("    error (" + label + "): " + str(exc))
    return None, session


def captcha_retry(session, body):
    # CAPTCHA가 뜨면 CAPTCHA_RETRY_COUNT번 쉬었다가 새 세션으로 재시도. 반환: (response or None, session)
    for retry in range(CAPTCHA_RETRY_COUNT):
        wait = random.uniform(*CAPTCHA_DELAY_RANGE)
        print("    [!] CAPTCHA 감지. " + str(round(wait, 1)) + "초 대기 후 재시도 "
              "(" + str(retry + 1) + "/" + str(CAPTCHA_RETRY_COUNT) + ")")
        time.sleep(wait)
        session = new_session()
        try:
            response = session.post(LIST_URL, data=body, timeout=120)
            response.raise_for_status()
            if not is_captcha(response.content):
                return response, session
        except Exception:
            continue
    return None, session


def fetch_by_keyword_excel(session, keyword, date_from, date_to, backfill_terms=None, kind="normal", covers=None):
    # 엑셀 내보내기로 한 번에 받는다. 반환: (results, status, note, session)
    # note가 EXCEL_UNAVAILABLE이면 호출자가 페이지 방식으로 대신 수집한다.
    backfill_terms = backfill_terms or []
    covers = list(covers) if covers else [keyword]

    def fetch(estimate_kind, label):
        nonlocal session
        body = build_search_body(keyword, date_from, date_to, excel=True, estimate_kind=estimate_kind)
        response, session = post_with_retry(session, body, label)
        if response is None:
            return None, STATUS_ERROR, "request_failed"
        if is_captcha(response.content):
            response, session = captcha_retry(session, body)
            if response is None:
                return None, STATUS_CAPTCHA, "captcha"
        if not is_excel_export(response.content, response.headers.get("Content-Type", "")):
            return None, STATUS_ERROR, EXCEL_UNAVAILABLE
        return response.content, STATUS_COMPLETE, ""

    content, status, note = fetch("", "excel all")
    if content is None:
        return [], status, note, session
    all_records = parse_excel_export(content)
    print("    excel: " + str(len(all_records)) + " rows")

    sleep_random(PAGE_DELAY_RANGE, "request delay")
    content, status, note = fetch(LINK_KIND_FILTER, "excel kind=" + LINK_KIND_FILTER)
    if content is None:
        return [], status, note, session
    kind3 = {record["계약번호"] for record in parse_excel_export(content)}
    for record in all_records:
        record["링크"] = detail_url(record["계약번호"], LINK_KIND_FILTER if record["계약번호"] in kind3 else "1")

    filtered = filter_records(all_records, covers, backfill_terms)
    print("    excel: " + str(len(filtered)) + " matched (" + str(len(kind3)) + " with kind=" + LINK_KIND_FILTER + ")")
    return filtered, STATUS_COMPLETE, "", session


def fetch_by_keyword(session, keyword, date_from, date_to, backfill_terms=None, checkpoint=None, kind="normal", covers=None):
    # keyword: S2B에 보낼 검색어, covers: 이 검색어가 담당하는 키워드들 (기본: 검색어 자신)
    # 반환: (results, status, last_page, session)
    backfill_terms = backfill_terms or []
    covers = list(covers) if covers else [keyword]
    max_pages = MAX_PAGES_BY_KEYWORD.get(keyword, MAX_PAGES_PER_KEYWORD)

    results = list(checkpoint.get("records", [])) if checkpoint else []
    page = int(checkpoint.get("next_page", 1)) if checkpoint else 1
    if checkpoint:
        print("    [checkpoint] " + str(page) + "페이지부터 이어서 수집 (저장된 " + str(len(results)) + "건)")
    status = STATUS_COMPLETE
    last_page = page - 1

    while max_pages is None or page <= max_pages:
        if page > 1:
            sleep_random(PAGE_DELAY_RANGE, "request delay")

        body = build_search_body(keyword, date_from, date_to, page=page)
        response, session = post_with_retry(session, body, "page " + str(page))
        if response is None:
            print("    [!] 요청이 계속 실패합니다. 이 구간은 체크포인트에 남기고 다음으로 넘어갑니다.")
            status = STATUS_ERROR
            break

        if is_captcha(response.content):
            response, session = captcha_retry(session, body)
            if response is None:
                print("    [!] CAPTCHA가 계속 뜹니다. 이 구간은 체크포인트에 남깁니다.")
                status = STATUS_CAPTCHA
                break

        records, has_data = parse_page(response.content)
        if not has_data:
            break

        filtered = filter_records(records, covers, backfill_terms)
        results.extend(filtered)
        last_page = page
        print("    page " + str(page) + ": " + str(len(records)) + " recv, " + str(len(filtered)) + " matched")
        save_checkpoint(keyword, covers, date_from, date_to, kind, results, page + 1, STATUS_PARTIAL)

        if len(records) == 0:
            break
        page += 1

    return results, status, last_page, session



def parse_keyword_selection(raw_keywords):
    requested = [keyword.strip() for keyword in (raw_keywords or '').split(',') if keyword.strip()]
    if not requested:
        return KEYWORDS[:]

    selected = []
    unknown = []
    for token in requested:
        lowered = token.lower()
        if lowered in ('all', '*') or token == '\uc804\uccb4':
            return KEYWORDS[:]

        match = re.fullmatch(r'(\d+)(?:\s*-\s*(\d+))?', token)
        if match:
            first = int(match.group(1))
            last = int(match.group(2) or match.group(1))
            if first > last:
                first, last = last, first
            if first < 1 or last > len(KEYWORDS):
                unknown.append(token)
                continue
            selected.extend(KEYWORDS[index - 1] for index in range(first, last + 1))
            continue

        if token not in KEYWORDS:
            unknown.append(token)
            continue
        selected.append(token)

    if unknown:
        raise ValueError('Unknown keyword or number: ' + ', '.join(unknown))

    unique_selected = []
    seen = set()
    for keyword in selected:
        if keyword in seen:
            continue
        seen.add(keyword)
        unique_selected.append(keyword)
    return unique_selected


def parse_backfill_terms(raw_terms):
    return [term.strip() for term in (raw_terms or "").split(",") if term.strip()]


def select_keywords(args):
    selected = KEYWORDS[:]
    if args.keywords:
        selected = parse_keyword_selection(args.keywords)

    if args.batch_size:
        if args.batch_size < 1:
            raise ValueError('--batch-size must be 1 or greater.')
        if args.batch_index < 1:
            raise ValueError('--batch-index must be 1 or greater.')
        start = (args.batch_index - 1) * args.batch_size
        end = start + args.batch_size
        if start >= len(selected):
            raise ValueError('Selected keyword batch is empty.')
        selected = selected[start:end]

    return selected


def fetch_all(date_from, date_to, keywords, backfill_terms=None, chunk_days=DEFAULT_CHUNK_DAYS, recrawl=False, mode=None):
    backfill_terms = backfill_terms or []
    kind = job_kind(backfill_terms)
    mode = (mode or DEFAULT_FETCH_MODE).lower()
    print("[period] " + display_date(date_from) + " ~ " + display_date(date_to))
    print("[keywords] " + ", ".join(keywords))
    print("[mode] " + mode + (" (엑셀 내보내기, 검색어·조각당 요청 2건; 안 되면 pages로 자동 전환)" if mode == FETCH_MODE_EXCEL else " (20건씩 페이지 넘김)"))
    if backfill_terms:
        print("[backfill excluded terms] " + ", ".join(backfill_terms))
    else:
        print("[exclude]  " + ", ".join(EXCLUDE_WORDS))
    jobs, skipped, chunks = build_jobs(keywords, date_from, date_to, chunk_days, recrawl, kind)
    print_job_plan(jobs, skipped, chunks, keywords)

    session = new_session()
    collected = []
    summary = {STATUS_COMPLETE: 0, STATUS_PARTIAL: 0, STATUS_CAPTCHA: 0, STATUS_ERROR: 0}

    # 이전 실행이 죽어서 누적 파일에 합쳐지지 못한 완료 체크포인트를 먼저 챙긴다.
    recovered = pending_checkpoint_results()
    if recovered:
        recovered_count = sum(len(records) for records in recovered)
        print("[checkpoint] 이전 실행의 완료 체크포인트 " + str(len(recovered)) + "개(" + str(recovered_count) + "건)를 함께 반영합니다.")
        collected.extend(recovered)

    for job_index, job in enumerate(jobs, 1):
        term = job["search_term"]
        covers = job["covers"]
        chunk_from, chunk_to = job["from"], job["to"]
        cooldown = HEAVY_KEYWORD_COOLDOWN.get(term, 0)
        if cooldown:
            print("[" + term + "] cooldown " + str(cooldown) + "s before searching...")
            time.sleep(cooldown)

        chunk_label = display_date(chunk_from) + ("~" + display_date(chunk_to) if chunk_from != chunk_to else "")
        covers_label = "" if covers == [term] else " (" + "+".join(covers) + ")"
        print("[" + term + "]" + covers_label + " " + chunk_label + " searching... (" + str(job_index) + "/" + str(len(jobs)) + ")")
        checkpoint = None if recrawl else load_checkpoint(term, chunk_from, chunk_to, kind)
        used_mode = mode
        if mode == FETCH_MODE_EXCEL:
            items, status, note, session = fetch_by_keyword_excel(session, term, chunk_from, chunk_to, backfill_terms, kind, covers)
            last_page = 1 if status == STATUS_COMPLETE else 0
            if note == EXCEL_UNAVAILABLE:
                print("    [excel] 엑셀 응답이 아닙니다. 이 구간은 페이지 방식으로 수집합니다.")
                used_mode = FETCH_MODE_PAGES
        if used_mode == FETCH_MODE_PAGES:
            items, status, last_page, session = fetch_by_keyword(
                session, term, chunk_from, chunk_to, backfill_terms, checkpoint, kind, covers
            )
        save_checkpoint(term, covers, chunk_from, chunk_to, kind, items, last_page + 1, status)
        for keyword in covers:
            record_ledger(keyword, chunk_from, chunk_to, status, last_page, len(items), kind, "requests-" + used_mode, "via " + term if keyword != term else "")
        summary[status] = summary.get(status, 0) + 1
        collected.append(items)
        print("  -> " + str(len(items)) + " found, " + status + "\n")

        if status == STATUS_CAPTCHA:
            # 같은 IP로 계속 두드려 봐야 나머지 작업도 CAPTCHA다. 지금까지 결과를 저장하고 실행을 접는다.
            remaining = len(jobs) - job_index
            notify("CAPTCHA로 수집 중단", term + " " + chunk_label + "에서 막힘. 남은 작업 " + str(remaining) + "개는 다음 실행에서 이어집니다.")
            print("[captcha] 남은 작업 " + str(remaining) + "개를 건너뛰고 지금까지 수집한 결과를 저장합니다.")
            break

        if job_index != len(jobs):
            sleep_random(KEYWORD_DELAY_RANGE, "keyword delay")

    all_results = merge_job_results(collected)
    print_run_summary(all_results, summary)
    return all_results


def print_run_summary(all_results, summary):
    print("=" * 55)
    print("이번 검색 결과: " + str(len(all_results)) + "건 (중복 제거)")
    print("구간 결과: 완료 " + str(summary[STATUS_COMPLETE]) + ", 부분 " + str(summary[STATUS_PARTIAL])
          + ", CAPTCHA " + str(summary[STATUS_CAPTCHA]) + ", 오류 " + str(summary[STATUS_ERROR]))
    if summary[STATUS_CAPTCHA] or summary[STATUS_ERROR] or summary[STATUS_PARTIAL]:
        print("미완료 구간은 같은 명령을 다시 실행하면 마지막 페이지부터 이어서 수집합니다.")


def stable_id(record):
    tender_no = record.get("계약번호") or record.get("tender_no") or ""
    if tender_no:
        return tender_no
    fallback = "|".join([
        record.get("계약명", ""),
        record.get("계약기관", ""),
        record.get("계약대상자", ""),
        record.get("금액", ""),
        record.get("계약체결일", ""),
    ])
    return "local-" + hashlib.md5(fallback.encode("utf-8")).hexdigest()[:12]


def school_level(institution):
    text = institution or ""
    if "초등학교" in text or re.search(r"(^|[^가-힣])초($|[^가-힣])", text):
        return "초"
    if "중학교" in text or re.search(r"(^|[^가-힣])중($|[^가-힣])", text):
        return "중"
    if "고등학교" in text or re.search(r"(^|[^가-힣])고($|[^가-힣])", text):
        return "고"
    return "기타"


def school_category(institution):
    text = institution or ""
    if any(token in text for token in ("교육청", "교육지원청", "교육원", "센터", "대학교")):
        return "기타기관"
    if "유치원" in text:
        return "유치원"
    if "초등학교" in text:
        return "초등학교"
    if "중학교" in text:
        return "중학교"
    if "고등학교" in text or "과학고" in text or "체육고" in text:
        return "고등학교"
    if "학교" in text:
        return "기타학교"
    return "기타기관"


_school_type_cache = None


def load_school_type_mapping():
    global _school_type_cache
    if _school_type_cache is not None:
        return _school_type_cache
    if not os.path.exists(SCHOOL_TYPE_MAPPING_FILE):
        _school_type_cache = {}
        return _school_type_cache
    try:
        with open(SCHOOL_TYPE_MAPPING_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
        _school_type_cache = data.get("labels", data if isinstance(data, dict) else {}) or {}
    except Exception as exc:
        print("[school-type] mapping load failed: " + str(exc))
        _school_type_cache = {}
    return _school_type_cache


def school_type(institution):
    normalized = normalize_school_name(institution)
    if not normalized:
        return ""
    mapping = load_school_type_mapping()
    direct = mapping.get(normalized)
    if direct:
        return direct
    for name, value in mapping.items():
        if name and (normalized in name or name in normalized):
            return value
    return ""


def normalize_school_name(value):
    return re.sub(r"\s+", "", value or "")


def school_lookup_names(value):
    raw = (value or "").strip()
    if not raw:
        return []
    seeds = [
        raw,
        re.sub(r"\([^)]*\)", "", raw).strip(),
        re.sub(r"\[[^\]]*\]", "", raw).strip(),
    ]
    names = []
    for seed in seeds:
        for candidate in (seed, seed.replace(" ", "")):
            for suffix in ("\ubcd1\uc124\uc720\uce58\uc6d0",):
                if candidate.endswith(suffix):
                    candidate = candidate[:-len(suffix)].strip()
            normalized = normalize_school_name(candidate)
            alias = SCHOOL_LOOKUP_ALIASES.get(normalized)
            for item in (candidate, alias):
                if item and item not in names:
                    names.append(item)
    return names

def short_region(value):
    text = value or ""
    for alias, region in REGION_ALIASES:
        if alias in text:
            return region
    return ""


# 전남과 광주가 통합된 가상의 행정구역명. "광주"가 REGION_ALIASES에서 "전남"보다 먼저 매치되어
# 이 접두어가 붙은 전남 기관(예: "전남광주통합특별시 순천교육지원청")이 전부 광주로 잘못 분류되던 문제를
# 여기서 먼저 처리해 막는다. 실제 데이터 확인 결과 이 접두어는 전남 쪽 기관에서만 쓰이고, 진짜 광주
# 지역 기관은 접두어 없이 원래 이름을 그대로 쓴다. 시/군 이름이 뒤따르면 해당 시/군이 세부지역으로
# 자연히 추론되고(REGION_DISTRICT_PREFIXES), 도 단위 기관명만 있으면 세부지역은 비워 둔다.
MIXED_REGION_PREFIXES = (
    ("전남광주통합특별시", "전남"),
)


def region_from_mixed_prefix(text):
    for prefix, region in MIXED_REGION_PREFIXES:
        if prefix in text:
            return {
                "region": region,
                "region_status": "direct",
                "region_source": "institution_name",
                "region_candidates": [],
            }
    return None


def region_from_institution_name(institution):
    text = institution or ""
    mixed = region_from_mixed_prefix(text)
    if mixed:
        return mixed
    for alias, region in REGION_ALIASES:
        if alias in text:
            return {
                "region": region,
                "region_status": "direct",
                "region_source": "institution_name",
                "region_candidates": [],
            }
    return None


def district_from_school_name(region, institution):
    name = normalize_school_name(institution)
    for lookup_name in school_lookup_names(institution):
        override = SCHOOL_DISTRICT_OVERRIDES.get(normalize_school_name(lookup_name))
        if override and (not region or override[0] == region):
            return override
    if not name or not any(suffix in name for suffix in SCHOOL_SUFFIXES):
        return "", ""
    region_items = [(region, REGION_DISTRICT_PREFIXES.get(region, {}))] if region else REGION_DISTRICT_PREFIXES.items()
    for region_name, district_map in region_items:
        for prefix, district in sorted(district_map.items(), key=lambda item: len(item[0]), reverse=True):
            if name.startswith(prefix):
                if not region:
                    suffix_index = min((name.find(suffix) for suffix in SCHOOL_SUFFIXES if suffix in name), default=-1)
                    middle = name[len(prefix):suffix_index] if suffix_index > len(prefix) else ""
                    if len(middle) < 2:
                        continue
                return region_name, district
    return "", ""


def strip_region_prefix_from_school_name(institution, region=""):
    text = normalize_school_name(institution)
    if not text or not any(suffix in text for suffix in SCHOOL_SUFFIXES):
        return ""
    aliases = sorted(REGION_ALIASES, key=lambda item: len(item[0]), reverse=True)
    for alias, alias_region in aliases:
        alias_text = normalize_school_name(alias)
        if region and alias_region != region:
            continue
        if not alias_text or not text.startswith(alias_text):
            continue
        stripped = text[len(alias_text):]
        if stripped and stripped != text and any(suffix in stripped for suffix in SCHOOL_SUFFIXES):
            return stripped
    return ""


def district_prefix_from_text(value):
    text = value or ""
    match = ADDRESS_DISTRICT_PATTERN.search(text)
    if not match:
        return ""
    district = match.group(1)
    if len(district) <= 1:
        return ""
    return district[:-1]


def support_office_from_region_district(region, district):
    if not region or not district:
        return ""
    override = DISTRICT_SUPPORT_OFFICE_OVERRIDES.get((region, district))
    if override:
        return override
    base = district[:-1]
    if region == "경기":
        return "경기도" + base + "교육지원청"
    if region == "전남":
        return "전라남도" + base + "교육지원청"
    if region == "전북":
        return "전북특별자치도" + base + "교육지원청"
    if region == "경북":
        return "경상북도" + base + "교육지원청"
    if region == "경남":
        return base + "교육지원청"
    if region == "충남":
        return "충청남도" + base + "교육지원청"
    if region == "충북":
        return "충청북도" + base + "교육지원청"
    if region == "강원":
        return "강원특별자치도" + base + "교육지원청"
    if region == "제주":
        return "서귀포시교육지원청" if district == "서귀포시" else "제주시교육지원청"
    return ""


def normalize_support_office_name(region, support_office):
    text = support_office or ""
    mixed_prefix = "전남광주통합특별시"
    if text.startswith(mixed_prefix):
        tail = text[len(mixed_prefix):]
        if region == "전남":
            return "전라남도" + tail
        if region == "광주":
            if tail.startswith("광주"):
                tail = tail[len("광주"):]
            return "광주광역시" + tail
    return text


def region_from_support_office(support_office):
    text = support_office or ""
    if not text:
        return ""
    mixed_prefix = "전남광주통합특별시"
    if text.startswith(mixed_prefix):
        tail = text[len(mixed_prefix):]
        district_base = tail.replace("교육지원청", "")
        jeonnam_bases = {district[:-1] for district in REGION_DISTRICT_PREFIXES.get("전남", {}).values()}
        return "전남" if district_base in jeonnam_bases else "광주"
    for alias, region in sorted(REGION_ALIASES, key=lambda item: len(item[0]), reverse=True):
        if alias in text:
            return region
    for region, district_map in REGION_DISTRICT_PREFIXES.items():
        for district in district_map.values():
            base = district[:-1]
            if text.startswith(base + "교육지원청") or text.startswith(base + "시교육지원청") or text.startswith(base + "군교육지원청") or text.startswith(base + "구교육지원청"):
                return region
    for (region, _district), office in DISTRICT_SUPPORT_OFFICE_OVERRIDES.items():
        if text == office:
            return region
    return ""


def support_office_matches_region(region, support_office):
    if not region or not support_office:
        return True
    support_region = region_from_support_office(support_office)
    return not support_region or support_region == region


def normalize_record_region_support(region, support_office):
    normalized_region = region or region_from_support_office(support_office)
    text = support_office or ""
    mixed_prefix = "전남광주통합특별시"
    if text.startswith(mixed_prefix):
        tail = text[len(mixed_prefix):]
        district_base = tail.replace("교육지원청", "")
        jeonnam_bases = {district[:-1] for district in REGION_DISTRICT_PREFIXES.get("전남", {}).values()}
        if district_base in jeonnam_bases:
            normalized_region = "전남"
        elif not normalized_region:
            normalized_region = "광주"
    normalized_support = normalize_support_office_name(normalized_region, text)
    if not support_office_matches_region(normalized_region, normalized_support):
        normalized_support = ""
    return normalized_region, normalized_support


def support_office_unit_label(region, support_office):
    text = normalize_support_office_name(region, support_office or "").strip()
    if region == "세종" and "세종" in text and "교육청" in text:
        return "세종"
    if not text or "교육지원청" not in text:
        return ""
    tail = text.replace("교육지원청", "").strip()
    prefixes = [
        "서울특별시", "부산광역시", "대구광역시", "인천광역시", "광주광역시", "대전광역시", "울산광역시",
        "세종특별자치시", "경기도", "강원특별자치도", "강원도", "충청북도", "충청남도",
        "전북특별자치도", "전라북도", "전라남도", "경상북도", "경상남도", "제주특별자치도",
    ]
    for prefix in prefixes:
        if tail.startswith(prefix):
            tail = tail[len(prefix):]
            break
    if tail.startswith("전남광주통합특별시"):
        tail = tail[len("전남광주통합특별시"):]
    for alias, alias_region in sorted(REGION_ALIASES, key=lambda item: len(item[0]), reverse=True):
        if alias_region == region and tail.startswith(alias):
            tail = tail[len(alias):]
            break
    tail = tail.strip()
    compound_labels = {
        "강남서초": "강남,서초",
        "강동송파": "강동,송파",
        "강서양천": "강서,양천",
        "동작관악": "동작,관악",
        "성동광진": "성동,광진",
        "성북강북": "성북,강북",
        "구리남양주": "구리,남양주",
        "동두천양주": "동두천,양주",
        "안양과천": "안양,과천",
        "군포의왕": "군포,의왕",
        "광주하남": "광주,하남",
        "화성오산": "화성,오산",
        "논산계룡": "논산,계룡",
        "괴산증평": "괴산,증평",
        "속초양양": "속초,양양",
    }
    if tail in compound_labels:
        return compound_labels[tail]
    if tail.endswith(("시", "군", "구")) and len(tail) > 1:
        tail = tail[:-1]
    return tail


def subregion_support_candidates(region, institution, candidates, business_place=""):
    found = []
    district_match = ADDRESS_DISTRICT_PATTERN.search(business_place or "")
    if district_match:
        support = support_office_from_region_district(region, district_match.group(1))
        if support:
            found.append(support)
    school_region, school_district = district_from_school_name(region, institution)
    support = support_office_from_region_district(school_region or region, school_district)
    if support:
        found.append(support)
    for candidate in candidates or []:
        normalized = normalize_region_candidate(candidate)
        if region and normalized.get("region", "") != region:
            continue
        support = support_office_from_region_district(normalized.get("region", ""), normalized.get("district", ""))
        if support:
            found.append(support)
        support = normalized.get("support_office", "")
        if support and support_office_matches_region(region, support):
            found.append(support)
    return found


def infer_subregion(region, support_office, institution="", candidates=None, business_place=""):
    region, support_office = normalize_record_region_support(region, support_office)
    found = subregion_support_candidates(region, institution, candidates or [], business_place)
    labels = []
    for support in found:
        label = support_office_unit_label(region, support)
        if label:
            labels.append(label)
    unique_labels = sorted(set(labels))
    if len(unique_labels) == 1:
        return unique_labels[0]
    label = support_office_unit_label(region, support_office)
    if label:
        return label
    if len(unique_labels) > 1:
        return " / ".join(unique_labels)
    return ""


def backfill_record_subregions(records):
    by_school_region = {}
    for row in records or []:
        institution = normalize_school_name(row.get("institution", ""))
        region = row.get("region", "")
        subregion = row.get("subregion", "")
        if institution and region and subregion:
            by_school_region.setdefault((institution, region), set()).add(subregion)
    changed = 0
    for row in records or []:
        if row.get("subregion", ""):
            continue
        institution = normalize_school_name(row.get("institution", ""))
        region = row.get("region", "")
        candidates = by_school_region.get((institution, region), set())
        if len(candidates) == 1:
            row["subregion"] = next(iter(candidates))
            changed += 1
    return changed


def normalize_region_candidate(candidate):
    normalized = dict(candidate or {})
    region = normalized.get("region", "")
    district = normalized.get("district", "")
    if region == "광주" and district in set(REGION_DISTRICT_PREFIXES.get("전남", {}).values()):
        region = "전남"
    normalized["region"] = region
    normalized["support_office"] = normalize_support_office_name(region, normalized.get("support_office", ""))
    return normalized


def support_office_from_institution(institution):
    text = institution or ""
    marker = "\uad50\uc721\uc9c0\uc6d0\uccad"
    marker_index = text.find(marker)
    if marker_index < 0:
        return ""
    before = text[:marker_index + len(marker)]
    start = max(before.rfind(" ") + 1, before.rfind("(") + 1, before.rfind(")") + 1)
    return before[start:].strip()


def strip_district_prefix_from_school_name(institution, district_prefix):
    text = normalize_school_name(institution)
    prefix = normalize_school_name(district_prefix)
    if not text or not prefix or not any(suffix in text for suffix in SCHOOL_SUFFIXES):
        return ""
    if not text.startswith(prefix):
        return ""
    stripped = text[len(prefix):]
    if stripped and stripped != text and any(suffix in stripped for suffix in SCHOOL_SUFFIXES):
        return stripped
    return ""


def school_candidate(row):
    address = row.get("ORG_RDNMA") or ""
    region = short_region(row.get("LCTN_SC_NM") or address)
    district = ""
    parts = address.split()
    if len(parts) >= 2:
        district = parts[1]
    return normalize_region_candidate({
        "school_name": row.get("SCHUL_NM", ""),
        "region": region,
        "district": district,
        "education_office": row.get("ATPT_OFCDC_SC_NM", ""),
        "support_office": row.get("JU_ORG_NM", ""),
        "address": address,
        "school_code": row.get("SD_SCHUL_CODE", ""),
    })


def fetch_school_candidates(institution):
    lookup_names = school_lookup_names(institution)
    cache_key = normalize_school_name(lookup_names[0]) if lookup_names else ""
    if not cache_key:
        return []
    if cache_key in _school_region_cache:
        return _school_region_cache[cache_key]
    candidates = []
    lookup_failed = False
    for lookup_name in lookup_names:
        name = normalize_school_name(lookup_name)
        params = {
            "Type": "json",
            "pIndex": "1",
            "pSize": "100",
            "SCHUL_NM": lookup_name,
        }
        try:
            url = NEIS_SCHOOL_INFO_URL + "?" + urlencode(params)
            response = requests.get(url, timeout=4)
            response.raise_for_status()
            data = response.json()
            rows = []
            for section in data.get("schoolInfo", []):
                if isinstance(section, dict) and isinstance(section.get("row"), list):
                    rows.extend(section["row"])
            exact = [row for row in rows if normalize_school_name(row.get("SCHUL_NM", "")) == name]
            candidates = [school_candidate(row) for row in (exact or rows)]
            if candidates:
                break
        except Exception as exc:
            lookup_failed = True
            print("[region] school lookup failed for " + lookup_name + ": " + str(exc))
    if candidates or not lookup_failed:
        _school_region_cache[cache_key] = candidates
    return candidates


def fetch_region_stripped_school_candidates(institution, region):
    stripped = strip_region_prefix_from_school_name(institution, region)
    if not stripped:
        return []
    return fetch_school_candidates(stripped)


def fetch_district_stripped_school_candidates(institution, district_prefix):
    stripped = strip_district_prefix_from_school_name(institution, district_prefix)
    if not stripped:
        return []
    return fetch_school_candidates(stripped)


def resolve_region(institution):
    direct = region_from_institution_name(institution)
    if direct:
        candidates = fetch_region_stripped_school_candidates(institution, direct.get("region", ""))
        if candidates:
            direct["region_candidates"] = candidates
            direct["region_source"] = "institution_name_neis_stripped"
        return direct
    if "학교" not in (institution or ""):
        return {"region": "", "region_status": "unknown", "region_source": "", "region_candidates": []}
    candidates = fetch_school_candidates(institution)
    if len(candidates) == 1:
        candidate = candidates[0]
        return {
            "region": candidate.get("region", ""),
            "region_status": "matched",
            "region_source": "neis_school_info",
            "region_candidates": candidates,
        }
    if len(candidates) > 1:
        return {
            "region": "",
            "region_status": "ambiguous",
            "region_source": "neis_school_info",
            "region_candidates": candidates,
        }
    district_region, district = district_from_school_name("", institution)
    if district_region and district:
        return {
            "region": district_region,
            "region_status": "matched",
            "region_source": "institution_district_prefix",
            "region_candidates": [],
        }
    return {"region": "", "region_status": "unknown", "region_source": "neis_school_info", "region_candidates": []}


def infer_support_office(region, institution, candidates, business_place=""):
    region = region or ""
    institution_support_office = support_office_from_institution(institution)
    if institution_support_office:
        return institution_support_office
    name = normalize_school_name(institution)
    district = ""
    district_match = ADDRESS_DISTRICT_PATTERN.search(business_place or "")
    if district_match:
        district = district_match.group(1)
    district_prefix = district[:-1] if district else ""
    district_rule_support_office = support_office_from_region_district(region, district)
    if district_rule_support_office:
        return district_rule_support_office
    school_region, school_district = district_from_school_name(region, institution)
    school_rule_support_office = support_office_from_region_district(school_region or region, school_district)
    if school_rule_support_office:
        return school_rule_support_office
    district_matched = []
    matched = []
    for candidate in candidates or []:
        if region and candidate.get("region", "") != region:
            continue
        district_support_office = support_office_from_region_district(candidate.get("region", ""), candidate.get("district", ""))
        if district_support_office:
            district_matched.append(district_support_office)
        if name and normalize_school_name(candidate.get("school_name", "")) != name:
            continue
        support_office = candidate.get("support_office", "")
        if support_office:
            matched.append(support_office)
    district_unique = sorted(set(district_matched))
    if len(district_unique) == 1:
        return district_unique[0]
    unique = sorted(set(matched))
    if len(unique) == 1:
        return unique[0]
    if not unique and len(candidates or []) == 1:
        only_candidate = (candidates or [{}])[0]
        if not region or only_candidate.get("region", "") == region:
            return only_candidate.get("support_office", "")
    if not unique:
        stripped_candidates = fetch_region_stripped_school_candidates(institution, region)
        stripped_matched = []
        for candidate in stripped_candidates:
            if region and candidate.get("region", "") != region:
                continue
            support_office = candidate.get("support_office", "")
            if support_office:
                stripped_matched.append(support_office)
        stripped_unique = sorted(set(stripped_matched))
        if len(stripped_unique) == 1:
            return stripped_unique[0]
    if district_prefix:
        district_candidates = fetch_district_stripped_school_candidates(institution, district_prefix)
        district_matched = []
        for candidate in district_candidates:
            if region and candidate.get("region", "") != region:
                continue
            support_office = candidate.get("support_office", "")
            if support_office:
                district_matched.append(support_office)
        district_unique = sorted(set(district_matched))
        if len(district_unique) == 1:
            return district_unique[0]
    return ""


def load_cumulative_json():
    if not os.path.exists(CUMULATIVE_JSON_FILE):
        return {"exported_at": "", "meta": {}, "records": []}
    try:
        with open(CUMULATIVE_JSON_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
        data.setdefault("records", [])
        return data
    except Exception as exc:
        backup = CUMULATIVE_JSON_FILE + ".broken_" + datetime.now().strftime("%Y%m%d_%H%M%S")
        os.replace(CUMULATIVE_JSON_FILE, backup)
        print("[json] 기존 누적 파일을 읽지 못해 백업했습니다: " + backup)
        print("[json] error: " + str(exc))
        return {"exported_at": "", "meta": {}, "records": []}


def consolidate_gwangju_region(region, subregion):
    # 광주는 전남과 통합된 행정구역이라 더 이상 독립된 시도로 다루지 않는다.
    # 자동 판정(NEIS 후보매칭, 옛 "광주광역시" 명칭, 구 이름 등) 어느 경로로 광주가 나오든
    # 여기서 최종적으로 전남/세부지역=광주 로 접는다.
    if region == "광주":
        return "전남", "광주"
    return region, subregion


def vendor_name_key(name):
    # 주식회사/(주)/㈜ 표기와 공백·괄호 차이만 다른 업체명을 같은 업체로 묶는 키
    compact = re.sub(r"\s+", "", name or "").lower()
    for token in ("주식회사", "(주)", "㈜", "（주）"):
        compact = compact.replace(token, "")
    return re.sub(r"[()\[\]·.,-]", "", compact)


# 상호에 제조사 이름이 들어간 계열 업체는 제조사 매출로 합친다 (비상교육FC, 비상교육 러닝 -> (주)비상교육).
# (아이스크림미디어·아이스크림아트처럼 이름만 비슷한 다른 회사는 넣지 않는다)
VENDOR_FAMILY_MERGES = (("비상교육", "(주)비상교육"),)


def build_vendor_canonical(counterparts):
    # 표기가 갈라진 업체는 가장 많이 쓰인 표기(동수면 사전순)로 통일한다. {원래 표기: 대표 표기}
    groups = {}
    for name in counterparts:
        key = vendor_name_key(name)
        if key and name != "미지정":
            bucket = groups.setdefault(key, {})
            bucket[name] = bucket.get(name, 0) + 1
    canonical = {}
    for bucket in groups.values():
        if len(bucket) > 1:
            best = sorted(bucket.items(), key=lambda item: (-item[1], item[0]))[0][0]
            canonical.update({raw: best for raw in bucket if raw != best})
    for token, target in VENDOR_FAMILY_MERGES:
        target_name = canonical.get(target, target)
        for name in sorted(set(counterparts)):   # 정렬: 만들 때마다 순서가 달라지지 않게
            if name and token in re.sub(r"\s+", "", name) and canonical.get(name, name) != target_name:
                canonical[name] = target_name
    return canonical


def is_vendor_courseware(counterpart):
    # 미래엔은 상호에 포함되면, 씨티(클래스팅)는 상호가 정확히 "(주)씨티"일 때만 코스웨어 업체로 본다.
    compact = re.sub(r"\s+", "", counterpart or "")
    if "미래엔" in compact:
        return True
    return compact.replace("주식회사", "").replace("(주)", "").replace("㈜", "") == "씨티"


VENDOR_COURSEWARE_AIDT_KEYWORDS = ("AIDT", "디지털 교육자료", "디지털교육자료", "AI디지털교과서", "AI 디지털 교과서", "발행사 AIDT")  # JS PURCHASE_TYPES의 aidt 키워드와 동일하게 유지

# ---------------------------------------------------------------------------
# 구매 유형 규칙 (대시보드 분류의 정본). 페이지 스크립트의 PURCHASE_TYPES로 그대로 실리고,
# 영업관리 화면(market.js)도 페이지에서 이 목록을 읽어 같은 기준으로 분류한다.
# 계약명에 키워드가 들어 있으면 위에서부터 처음 걸리는 유형으로 본다 (공백·대소문자 무시).
# 단, 코스웨어의 '코스웨어' 한 단어는 다른 유형 키워드가 하나도 없을 때만 코스웨어로 본다.
# ---------------------------------------------------------------------------
PURCHASE_TYPES = [
    {"key": "aidt", "label": "AI디지털 교육자료 (AIDT)", "keywords": ["AIDT", "디지털 교육자료", "디지털교육자료", "AI디지털교과서", "AI 디지털 교과서", "발행사 AIDT"]},
    {"key": "courseware", "label": "코스웨어", "keywords": ["코들", "Codle", "초코팝", "초코클래스", "달달", "옥수수", "홈런", "아이스크림홈런", "밀크티", "스마트올", "엘리하이", "자작자작", "클래스팅", "클래스팅 AI", "토도수학", "알공 수학", "똑똑수학탐험대", "토도한글", "러니", "레서", "매일국어T", "리드", "토도영어", "알공 영어", "쿠키영어", "리딩앤", "리딩게이트", "리딩오션", "원아워", "영어독후활동프로그램", "코드모스", "엘리스스쿨", "엘리스 LXP", "플랭", "플랭스쿨", "스쿨런", "두드림", "AI 코스웨어", "코스웨어", "지니아튜터", "매쓰홀릭", "매쓰홀릭T", "스쿨플랫", "매쓰플랫", "수학대왕", "기출탭탭", "일프로연산", "문제은행", "진단평가", "학력진단", "단원평가", "리드 인공지능 문해력 진단", "수학 학습 프로그램", "평가지원", "평가", "아이글", "AiGLE", "밀크T", "홀링", "Ai영어쌤", "2MEU", "온라인 학습콘텐츠", "Literacy Pro", "EBS play", "EBS 플레이", "EBS 프리미엄", "EBS 초등프리미엄", "EBS 중학프리미엄", "EBS 학교 단체", "EBS 단체", "온라인 강의", "온라인 강좌"]},
    {"key": "teacherAi", "label": "교사업무지원 AI", "keywords": ["마이클", "MyClass", "My Class", "이음AI", "이음 AI", "AI 구독", "AI구독", "인라인AI", "인라인 AI", "InlineAI", "Inline AI", "유튜브", "YouTube", "GPT", "지피티", "챗지피티", "클로드", "Claude", "제미나이", "Gemini", "캡컷", "CapCut", "진로진학상담", "수파베이스", "Supabase", "supabase", "커서", "Cursor", "Google AI Pro", "구글 AI", "Grok", "퍼플렉시티", "Perplexity", "구글원", "구글 원", "Google One", "마누스", "Manus", "하마룸", "헬피챗", "링크원"]},
    {"key": "tool", "label": "수업도구", "keywords": ["젠스파크", "Genspark", "학습지원", "Zoom", "줌", "Vrew", "vrew", "브루", "캔바", "Canva", "미리캔버스", "젭", "ZEP", "카훗", "Kahoot", "북크리에이터", "패들렛", "Padlet", "감마", "Gamma", "수노", "Suno", "뤼튼", "노션", "Notion", "띵커벨", "퀴즈앤", "클래스카드", "퀴즈렛", "다했니", "슬라이도", "망고보드", "투닝", "스픽", "Speak", "일레븐랩스", "ElevenLabs", "런웨이", "Runway", "미드저니", "Midjourney", "교우관계", "화상영어", "메타버스", "클링AI", "클링", "공학도구", "심스페이스", "마음일기", "AI대화", "감정사전", "마음관리", "라포라포", "냅킨AI", "냅킨 AI", "아트봉봉", "힉스필드", "히그스필드", "스카이워크", "Snorkl", "스노클"]},
    {"key": "hardware", "label": "하드웨어·디바이스", "keywords": ["태블릿", "태블릿PC", "태블릿 PC", "태블릿컴퓨터", "태블릿 컴퓨터", "테블릿", "테블릿PC", "테블릿 PC", "노트북", "전자칠판", "충전함", "실물화상기", "실물 화상기", "크롬북", "아이패드", "거치대", "갤럭시탭", "갤럭시 탭", "S10FE", "S11", "키보드", "마우스", "카메라", "웹캠", "모니터", "스마트기기", "디바이스", "비스포크", "무선청소기", "청소기", "AI제트", "청정스테이션", "텔레비전", "냉장고", "스피커", "스마트플러그"]},
    {"key": "coding", "label": "코딩", "keywords": ["코딩", "Coding", "퓨너스"]},
    {"key": "material", "label": "교구·실물자료", "keywords": ["레고", "LEGO", "스파이크", "포디랜드", "4D프레임", "고피쉬", "카드게임", "보드게임", "키트", "모형", "드론", "로봇", "메이커", "3D펜", "VR", "AR", "망원경", "현미경", "과학탐구 도구", "NFC", "키링", "DIY", "카미봇"]},
    {"key": "book", "label": "교재·도서", "keywords": ["만점왕", "EBS", "워크북", "문제집", "받아쓰기", "일일수학", "기능중심수학", "한걸음 수학", "학습지", "교과서 외", "권세트", "4권세트", "느린학습자용 교재 세트", "초등 쓰기 워크북", "디딤돌 초등", "수학리더", "하루한장독해"]},
    {"key": "aiep", "label": "AIEP(AI데이터 교육플랫폼)", "keywords": ["디지털플랫폼 운영 및 유지관리", "AI-데이터 중심"]},
    {"key": "service", "label": "연수·컨설팅·용역", "keywords": ["연수", "강사", "컨설팅", "직무연수", "교원연수", "운영용역"]},
    {"key": "etcDevice", "label": "기타기기", "keywords": []},
    {"key": "uncategorized", "label": "미분류", "keywords": []},
]
# 계약 하나하나를 손으로 정한 유형 (계약번호 → 유형 key). 아래 자동 보조 규칙보다 먼저다.
PURCHASE_TYPE_MANUAL_OVERRIDES = {
    "202608031409153": "tool",
    "202607161381940": "tool",
    "202607161380648": "tool",
    "202606301340573": "tool",
    "202606301340572": "tool",
    "202606301340571": "tool",
    "202606261336675": "tool",
    "202606221322176": "tool",
    "202605221258266": "tool",
    "202604301207798": "tool",
    "202604271195124": "tool",
    "202604271195767": "tool",
    "contract:R26TA02260184": "aiep",
    "contract:R26TA01931534": "aiep",
    "contract:R26TA01573010": "aiep",
}
# 미분류 재검토(2026-12-07)에서 규칙으로 묶이지 않아 건별로 정한 유형은 purchase_type_manual_overrides.json 에 둔다.
try:
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "purchase_type_manual_overrides.json"), "r", encoding="utf-8") as _overrides_file:
        PURCHASE_TYPE_MANUAL_OVERRIDES.update(json.load(_overrides_file).get("overrides", {}))
except (OSError, ValueError):
    pass
# 키워드에 하나도 걸리지 않은 계약(미분류)을 계약명 표현으로 한 번 더 나누는 보조 규칙 (2026-11-24).
#   1) 구독·이용권·라이선스·소프트웨어            -> 코스웨어  ("프로그램 구독", "소프트웨어 라이선스 구입")
#   2) 물품                                       -> 기타기기  ("AI 디지털 활용 선도학교 운영 물품 구입")
#   3) 에듀테크·프로그램                          -> 코스웨어  ("에듀테크 구입", "프로그램 구입")
# 물품이 2)에서 먼저 걸리므로 "에듀테크 물품 구입", "프로그램 운영 물품 구입"은 기타기기다.
# 태블릿·노트북처럼 다른 유형 키워드가 있는 계약은 이 규칙까지 오지 않는다 (그 유형 그대로).
FALLBACK_COURSEWARE_STRONG = ("구독", "이용권", "라이선스", "라이센스", "소프트웨어")
FALLBACK_ETC_DEVICE = ("물품",)
FALLBACK_COURSEWARE_WEAK = ("에듀테크", "프로그램")


def normalize_search_text(value):
    # 페이지 스크립트의 normalizeSearchText와 같다 (소문자 + 공백 제거)
    return re.sub(r"\s+", "", (value or "").lower())


def classify_purchase_type_key(name):
    # 페이지 스크립트의 classifyPurchaseType 키워드 판정과 같다 (수동 지정·업체 지정은 뺀 순수 키워드 판정)
    text = normalize_search_text(name)
    courseware_generic = False
    for purchase_type in PURCHASE_TYPES:
        for keyword in purchase_type["keywords"]:
            if normalize_search_text(keyword) in text:
                if purchase_type["key"] == "courseware" and keyword in ("코스웨어", "AI 코스웨어"):
                    courseware_generic = True
                if purchase_type["key"] != "courseware" or keyword != "코스웨어":
                    return purchase_type["key"]
    return "courseware" if courseware_generic else "uncategorized"


def fallback_purchase_type_key(name):
    # 미분류로 남는 계약명에만 쓴다. 해당 없으면 ""
    text = normalize_search_text(name)
    if any(word in text for word in FALLBACK_COURSEWARE_STRONG):
        return "courseware"
    if any(word in text for word in FALLBACK_ETC_DEVICE):
        return "etcDevice"
    if any(word in text for word in FALLBACK_COURSEWARE_WEAK):
        return "courseware"
    return ""


# 시도교육청이 직접 하는 플랫폼·서비스 구축/도입 계약은 AIEP(AI데이터 교육플랫폼)로 모은다 (2026-11-24).
#   예: "경상북도교육청 에듀테크 도입 특화 서비스 구축", "세종 인공지능 교수학습 플랫폼 특화서비스 구축",
#       "AI 서·논술형 평가지원시스템 솔루션 도입 및 운영", "2026 인공지능 교육서비스(AI영어읽기) 라이선스 구입"
# 조건 (모두 만족):
#   - 발주 기관이 시도교육청 본청·소속 부서·직속기관 (교육지원청, 학교·유치원은 아님)
#   - 계약명에 SIDO_OFFICE_PLATFORM_TERMS 가 있고 SIDO_OFFICE_PLATFORM_EXCLUDES 는 없다
#   - 계약명에 특정 제품·도구 키워드가 없다 (토도영어·클로드처럼 제품이 분명하면 그 유형 그대로)
SIDO_OFFICE_RE = re.compile(
    r"(서울특별시|부산광역시|부산시|전남광주통합특별시|대구광역시|인천광역시|광주광역시|대전광역시|울산광역시|세종특별자치시|경기도|강원특별자치도|강원도"
    r"|충청북도|충청남도|전북특별자치도|전라북도|전라남도|경상북도|경상남도|제주특별자치도)교육청")
SIDO_OFFICE_PLATFORM_TERMS = ("구축", "플랫폼", "특화서비스", "교육서비스", "교육시스템", "AI서비스", "도입", "챗봇", "교육비서")
SIDO_OFFICE_PLATFORM_EXCLUDES = ("물품", "용품", "인쇄", "홍보", "원가계산", "비상벨")
# 교육청 플랫폼 이름: 계약명에 이 이름이 있으면 제품 키워드가 있어도 AIEP로 본다
# (전남 "아이모두", 광주 "광주아이온(AI-ON)"에 붙여 쓰려고 교육청이 사는 프로그램·도구)
SIDO_OFFICE_PLATFORM_NAMES = ("아이모두", "아이온")
# 코스웨어 키워드 가운데 제품 이름이 아닌 일반 표현 (제품이 분명한지 볼 때 뺀다)
COURSEWARE_GENERIC_KEYWORDS = ("코스웨어", "AI 코스웨어", "문제은행", "진단평가", "학력진단", "단원평가", "평가지원", "평가",
                               "수학 학습 프로그램", "영어독후활동프로그램", "두드림")


def is_sido_office(institution):
    compact = re.sub(r"\s+", "", institution or "")
    if not SIDO_OFFICE_RE.search(compact) or "교육지원청" in compact:
        return False
    return not re.search(r"(학교|유치원)$", compact)


def has_specific_type_keyword(name):
    # 계약명에 특정 제품·도구·품목 키워드가 있는지 (코스웨어 일반 표현과 AIEP 키워드는 세지 않는다)
    text = normalize_search_text(name)
    for purchase_type in PURCHASE_TYPES:
        if purchase_type["key"] == "aiep":
            continue
        for keyword in purchase_type["keywords"]:
            if purchase_type["key"] == "courseware" and keyword in COURSEWARE_GENERIC_KEYWORDS:
                continue
            if normalize_search_text(keyword) in text:
                return True
    return False


def is_sido_office_platform(name, institution):
    if not is_sido_office(institution):
        return False
    text = normalize_search_text(name)
    if any(word in text for word in SIDO_OFFICE_PLATFORM_EXCLUDES):
        return False
    if any(platform in text for platform in SIDO_OFFICE_PLATFORM_NAMES):
        return True
    if not any(normalize_search_text(term) in text for term in SIDO_OFFICE_PLATFORM_TERMS):
        return False
    return not has_specific_type_keyword(name)


# 어느 유형에도 들지 않는(미분류로 남을) 계약 가운데 교육 제품 구매와 무관한 것 (2026-11-24).
# 인쇄·홍보물, 시상품·상품권, 가구·시설·임차, 다과, 내용을 알 수 없는 운영비 지출 등.
# 유형 키워드가 있는 계약에는 적용하지 않는다 ("태블릿 임차"는 하드웨어 그대로).
# 계약(학교장터 계약, 나라장터 계약)에만 쓴다 — 입찰공고·발주계획에는 쓰지 않는다 ("AI 학습 플랫폼 임차" 공고를 놓치지 않게).
UNCATEGORIZED_EXCLUDE_RE = re.compile(
    "인쇄|제본|현수막|리플렛|문집|발간"
    "|시상|상품권|기념품|상장"
    "|가구|의자|인테리어|부스(?!트)|임차|대여|방수|건축설계|캐노피|블라인드|변전실|단체복"
    "|과자|다과|초콜릿"
    "|운영비")

# 유형 키워드가 있어도 빼는 계약: 성과보고회·성과공유회·발표회 같은 행사의 운영·위탁·운영물품 (2026-12-09).
# 계약(학교장터 계약, 나라장터 계약)에만 쓴다 — 입찰공고·발주계획은 그대로 둔다 ("연수 및 성과공유회 위탁 용역" 공고).
CONTRACT_EVENT_EXCLUDE_RE = re.compile(r"보고회|공유회|발표회")
# 유형 키워드가 있어도 빼는 계약: 강사·업체가 와서 하는 프로그램·교육 운영 위탁 (2026-12-09).
#   "AI미래탐험대 프로그램 운영 위탁", "코딩교육 위탁 운영", "두드림학교 요리수업 위탁운영"
# 키워드 유형이 코스웨어·코딩·교구이거나 없을 때만 뺀다 — 연수 위탁(연수·컨설팅·용역), 화상영어 위탁(수업도구), 위탁감리(AIEP)는 그대로.
# 코스웨어·학습콘텐츠를 사는 것이 분명하거나 플랫폼 사업(위탁감리 등)이면 남긴다 ("AI코스웨어 지원 위탁 운영", "온라인 학습콘텐츠 운영 위탁"). 계약에만 쓴다.
CONTRACT_CONSIGN_TYPES = ("courseware", "coding", "material", "uncategorized")
CONTRACT_CONSIGN_KEEP_RE = re.compile(r"코스웨어|학습 ?콘텐츠|플랫폼|감리")


def is_consigned_program(name):
    name = name or ""
    return "위탁" in name and not CONTRACT_CONSIGN_KEEP_RE.search(name) and classify_purchase_type_key(name) in CONTRACT_CONSIGN_TYPES


# ---------------------------------------------------------------------------
# 미분류 재검토 규칙 (2026-12-07). 위 키워드·보조 규칙으로 유형이 정해지지 않은 계약명에만 쓴다.
#   review_decision(계약명, 계약대상자, source) -> (유형 key 또는 "", 제외 사유 또는 "")
#   유형이 나오면 그 유형으로 분류한다. 제외 사유가 나오면 계약(학교장터 계약·나라장터 계약)을 수집에서 뺀다
#   (입찰공고·발주계획은 빼지 않고 미분류로 둔다).
# 보는 순서: 제품 이름 -> 무관한 품목(제외) -> 업체 -> 일반 표현 -> 검색어 오탐(제외) -> 강사형 교육·위탁(제외)
# ---------------------------------------------------------------------------
def _review_re(pattern):
    return re.compile(pattern, re.I)


# 1) 계약명에 제품·품목 이름이 있는 것
REVIEW_NAMED_TYPES = [
    ("aidt", _review_re(r"디지[털텔] ?교과서|대지털교육자료|인공지능 교과서|교과서형 AI")),
    ("courseware", _review_re(
        r"마타수학|메타수학|리딩비|원서학습|스마트리영어|잉글리쉬캐슬|세종파닉스|체리스쿨|알프로연산|일프로연산|스마트스피드업수학|풀리수학|도토 ?수학"
        r"|토도|알공|매쓰케이프|문제G|문항생성기|스피킹버디|셀파키즈수학")),
    ("teacherAi", _review_re(
        r"오픈라우터|OpenRouter|OpenAI|릴리스|Lilys|라이너|Liner|퀼봇|QuillBot|딥엘|DeepL(?![A-Za-z])|헤이젠|HeyGen|나노바나나|이보토|Evoto|크레아|Krea"
        r"|하이루오|Hailuo|디비드|Deevid|노벨AI|NovelAI|루마AI|LumaAI|스테이블 디퓨전|메쉬 AI|meshy|VEO3|구글 플로우|파이어플라이|higgsfield"
        r"|Copilot|코파일럿|Notebook|코랩|CUSOR|캐럿|팩트챗|따능AI|클리포AI|챗피티|재미나이|구글 클라우드")),
    ("tool", _review_re(
        r"클립 스튜디오|CLIP STUDIO|파워디렉터|어도비|듀오링고|Duolingo|멘티미터|Mentimeter|워드월|Wordwall|패들릿|아하 슬라이드|브리스크|레드멘타|Redmenta"
        r"|퀴지즈|Quizizz|뮤지아|밀리의서재|과학동아AiR|dbpia|보이스캡션|TkitaCaption|라이브캡션|동시통역 ?서비스|통.?번역 ?시스템|딜라이텍스|심그라운드|글잼"
        r"|리로스쿨|모의 ?면접|면접 실전연습|진로정보 시스템|진로진학 (솔루션|시스템)|학생부·진로진학|클래스고")),
    ("material", _review_re(
        r"큐브로이드|기어블록|네오씽카|자율주행차|자율주행 ?자동차|자율주행 경기장|라인 트레이스|미러봇|빈치봇|코드위즈|(?<![A-Za-z])MODI(?![A-Za-z])|아두이노|라즈베리파이"
        r"|라즈봇|마이크로비트|(?<![A-Za-z])VEX(?![A-Za-z])|스피로|라쿤봇|로보독|고릴라셀|네오봇|코코캠|로보티즈|고카트|로보로보"
        r"|탱고보드|매직큐브|자석 ?블[럭록]|수학실로폰|분수학습|분수 타일|퍼즐|러닝리소스|계산기|수학학습센터|수학트레인|다면체|평면도형|양팔 저울|스도쿠"
        r"|수학공부 ?세트|확률탐구기|큐볼루션")),
    ("book", _review_re(
        r"(영어|영문|외국어) ?원서|원서 ?(구입|구매|도서)|국외서|모의고사|수학도둑|쎈|개념 ?연산|기적의|독해력|독해가|독해전략|단어장|수학사전|영어 ?사전|국어 ?사전"
        r"|어휘|따라쓰기|필사|TOEFL|수능 영어|서적 구입")),
]
# 나라장터에만: 교육부·교육청의 교수학습 플랫폼 구축·고도화·운영 사업
REVIEW_G2B_AIEP_RE = _review_re(r"맞춤형 교수학습 플랫폼|공공학습플랫폼|학습관리시스템 운영|통합학습플랫폼|정보전략계획|(?<![A-Za-z])ISP(?![A-Za-z])|K-SHIFT")

# 2) 교육 제품 구매와 무관한 품목 (제외)
REVIEW_EXCLUDE_GROUPS = [
    ("시설 공사·설비·청소", _review_re(
        r"리모델링|도장|도색|시공|건축 ?설계|실시설계|설계 ?용역|(구축|시설|전기) ?설계|(교육실|교실|수학실|교육공간) ?구축(?!용)|감리|수배전반|개폐기|전등|조명기구|배선|선로|케이블 정비|랜 포설|랜포트|통신선|네트워크 설치|무선망"
        r"|청소(?!년)|소독(?!기)|제초|조경|필터|보수|교체|간판|현판|어닝|휀스|울타리|페인트|코킹|힌지|마루|분전함|철거|안테나|전광판|환경 ?개선|현대화 구축|인프라 구축"
        r"|환경조성|전기통신|유지관리비|건설|유지보수계약|해수냉각기|공기조화|공기순환|주차장|증축")),
    ("가구·집기", _review_re(
        r"책상|책걸상|테이블|수납장|붙박이장|캐비닛|칠판|게시판|타공|탁자|안내판|시약장|작업대|리프트|도구함|벽시계|바구니|보관함|리빙박스|이사박스|인피니티미러|벽지|비닐|사이니지")),
    ("가전·생활·안전·체육·음악 용품", _review_re(
        r"온수기|제세동기|심장충격기|소독기|음식물|냉.?난방기|온풍기|가스레인지|수비드|분무기|드릴|워셔액|휠체어|지우개|헤드기어|피아노|바이올린|장갑|유도매트|피펫"
        r"|전동비행기|눈 운동기|안구운동기|스마트가든|식물재배기|포토박스|사진기|스마트홈 플러그|전기요금|바둑판|마이크(?!로)|라벨|쓰레기통|휴지통|라디에이터|선풍기|세단기|복사기"
        r"|체력측정기|피부진단기|인바디|체중계|키오스크|혈압계|사격장비|라이딩 시뮬레이터|스포츠 영상|탐지장비|탐지기|부정행위|드럼 패드|악기|이펙터|CD 플레이어|CD 카세트"
        r"|라디오|손난로|보조배터리|무풍|오브제컬렉션|무빙스타일|리모컨|스마트기타|촬영 장비|방송실|방송장비|음향|프리젠터|레이저포인터|거리측정기|게임기|게임팩|비상벨"
        r"|스마트카라|릴콘센트|걸상|소화기|포스터")),
    ("소모품·사무용품·문구", _review_re(
        r"소모품|사무용품|토너|복사용지|중질지|건전지|케이블|이어폰|헤드셋|USB|SD카드|충전기|필라멘트|생수|커피|물티슈|손소독|종량제|포스트잇|스티커|스탬프|샤프|볼펜|분필"
        r"|파스텔|색종이|문구세트|수첩|연습장|스테플러|테이프|결재판|핸드피켓|청소용품|의약품|활명수|비타민|삼각대|짐벌|터치펜|외장하드|잉크|카트리지|페이퍼 용지"
        r"|운영 ?용품|수업 ?용품|학습용품|출력 용품|프레파라트|휴지|장식품")),
    ("상품·홍보·유니폼·체육", _review_re(
        r"상품(?!권)|격려|홍보|유니폼|훈련복|피복|활동복|의상|훈련용품|체육용품|체육과|스포츠클럽|셔틀콕|배구공|피클볼|족구|음악과")),
    ("행사·여행·워크숍·연구", _review_re(
        r"워크숍|워크샵|(?<![가-힣])버스|관광|투어|답사|탐방|박람회|콘서트|뮤지컬|포럼|한마당|배움자리|설명회|성과공유회|아이디어톤|해커톤|기행|숙박|산책|올림픽|교육극|응시료"
        r"|실태 조사|연구 ?용역|위탁연구|연구$|모델 개발 연구|분석 연구|원가계산|임대|렌탈|인솔|이음마당|과학의날|Science day|AI 데이|디딤돌데이")),
    ("교과서·콘텐츠 개발 용역", _review_re(r"콘텐츠 .*개발|자료 개발|자막 개발|웹사이트 개발|교과서\(|교과서 정산")),
    ("내용을 알 수 없는 계약", _review_re(r"^AI봇$")),
]

# 3) 업체로 정하는 유형: (유형, 업체 정규식, 계약명 정규식 — None이면 계약명을 보지 않는다)
REVIEW_VENDOR_TYPES = [
    ("aidt", _review_re(r"와이비엠|동아출판|아이스크림미디어|씨마스"), _review_re(r"교육자료|수학자료|교과서")),
    ("aidt", _review_re(r"천재교과서|비상교육"), _review_re(r"AI 교육자료|정보 교육자료|인공지능 교과서")),
    ("courseware", _review_re(
        r"아이스크림에듀|천재교과서|천재교육|프리윌린|마타에듀|웅진씽크빅|디엔소프트|에누마코리아|팀플백|아이포트폴리오|리딩게이트|리딩스타|비상교육|메가클래스|슬링"
        r"|매쓰마스터|메타교육|신지식교육|커넥트에듀|팀모노리스|엘리스그룹|^씨티$|감각교육|퍼블위즈"), None),
    ("coding", _review_re(r"퓨너스"), None),
]

# 4) 강사가 와서 하는 교육·특강·위탁 운영 (제외어 "강사·체험·캠프·행사"와 같은 성격). 일반 표현보다 먼저 본다.
REVIEW_INSTRUCTION_RE = _review_re(
    r"특강|위탁|교육 ?운영|수업 +운영|교실 운영|동아리 운영|동아리 활동|찾아가는|찾아오는|프로젝트 운영|캠프|CAMP(?![A-Za-z])|교육$|교육 계약|교육계약|교육 실시|교육 ?견적"
    r"|교육비|방과후|중재교육|클래스 견적|운영 계약|운영$|체험|체힘|교육 활동|교육활동|윤리 교육|리터러시 교육|역량 ?강화 교육|정보교육|영어교육|AI교육|SW 교육|융합교육"
    r"|진로탐색|주제탐구|탐구활동 견적|프로젝트 계약|과정 운영|이수제|멘토링|맞춤형 건강교실|운영 관련 견적|수업 운영 계약|창의융합 수업|수업 견적|웹툰교실|자격증반"
    r"|지원비|운영 의뢰|프로젝트  견적|디지털 놀이터|학력신장 운영|미래교육$|진단 ?검사|심층진단|심리검사")
# 강사형 표현이 있어도 무엇을 사는지 분명하면 구매로 본다
REVIEW_PURCHASE_PHRASE_RE = _review_re(r"(SW|소프트웨어|플랫폼|콘텐츠|컨텐츠|계정|사용권|이용권|서버) ?(구입|구매)")

# 5) 일반 표현. 유형이 None이면 제외 (AI 번역기·스마트안경·교실 장비처럼 교육 제품이 아닌 기기)
REVIEW_GENERIC_TYPES = [
    ("teacherAi", _review_re(
        r"생성형|생성행|AI ?계정|계정 ?구입|계정 사용|계정 구매|계정 추가|LLM|(?<![A-Za-z])API(?![A-Za-z])|크레딧|AI ?도구|AI ?서비스|업무지원 AI|AI ?구입|AI 구매"
        r"|AI 사용료|AI 사용권|AI이용|AI 보조도구|AI 활용 서비스|AI 통합 플랫폼")),
    ("hardware", _review_re(
        r"GPU|서버|컴퓨터|(?<![A-Za-z])PC(?![A-Za-z])|갤럭시 ?북|(?<![가-힣])그램|스마트패드|단말기|디스플레이(?! ?안경)|스탠바이미|3D ?프린터|프린터|각인기|IPAD|셋톱박스|그래픽 어댑터|레이져")),
    (None, _review_re(
        r"번역기|통역기|전자사전|보카펜|번역펜|스마트 ?안경|스마트 ?글래스|디스플레이 ?안경|웨어러블캠|녹음기|사운드패드|학습 비콘|로봇|인터랙티브|인터렉티브|3차원 공간수업"
        r"|AI-CoSpace|K보드|수업장비|교육장비|교육기구|실습장비|장비 구입|미러링|IOT시스템|화상회의|엠클래싱|M-AI|과학플러스|스마트카트|(?<![A-Za-z])XR(?![A-Za-z])"
        r"|교육용품|실습용품|과학용품|교보재|기자개|기가재|용품 구입|모형")),
    ("courseware", _review_re(
        r"플랫폼|풀랫폼|콘텐츠|컨텐츠|콘탠츠|콘턴츠|컨텐트|콘덴츠|사용료|이용료|사용권|SW ?구입|교육용 ?SW|활용 ?SW|기반 SW|수학 SW|수업용 SW|앱|어플리케이션|솔루션|솔수션"
        r"|학습 ?시스템|코스웨워|에듀데크|수강료|온라인 영어|AI ?튜터")),
    ("tool", _review_re(r"디지털 ?도구|수업 ?도구|학습 ?도구|교수학습 도구|활용 도구|교수개발 도구|수업활동도구|지원 도구")),
]
REVIEW_DEVICE_EXCLUDE_LABEL = "교육 제품이 아닌 AI 기기·장비"
REVIEW_INSTRUCTION_LABEL = "강사형 교육·특강·위탁 운영"

# 6) 검색어가 다른 낱말 속에 걸린 것 (그 검색어 하나로만 수집된 계약명에 쓴다)
REVIEW_AI_EMBED_OK_RE = re.compile(r"OpenAI|NovelAI|LumaAI|AIEP|AIoT|AIDT|SWAI|AIP|AID교육|AID 범교과", re.I)
REVIEW_MATH_FALSE_RE = re.compile(r"교수학습|교수학급|우수학교|우수학급|우수학생|수학능력|수학능혁|수학 ?여행|수학여|특수학|수학동 |수학과동")
REVIEW_KOREAN_FALSE_RE = re.compile(r"중국어|국어로드")


def review_false_keyword(name):
    name = name or ""
    matched = set(keyword for keyword in KEYWORDS if keyword in name)
    if matched == {"AI"} and not re.search(r"(?<![A-Za-z])AI(?![A-Za-z])", name) and not REVIEW_AI_EMBED_OK_RE.search(name):
        return "검색어 오탐: AI가 다른 영어 낱말 속 (RINNAI·HAINS·MAIN 등)"
    if matched == {"수학"} and "수학" not in REVIEW_MATH_FALSE_RE.sub("", name):
        return "검색어 오탐: 수학이 다른 낱말 속 (교수학습·우수학교·수학능력시험 등)"
    if matched == {"국어"} and "국어" not in REVIEW_KOREAN_FALSE_RE.sub("", name):
        return "검색어 오탐: 국어가 다른 낱말 속 (중국어 등)"
    if matched == {"마타"} and re.search(r"마타바|마타타", name):
        return "검색어 오탐: 마타가 다른 낱말 속"
    if matched == {"지니아"} and "지니아트" in name:
        return "검색어 오탐: 지니아가 다른 낱말 속"
    if matched and matched <= {"미래엔", "천재교육"} and re.search(r"교과서|시험지|받침대", name):
        return "검색어 오탐: 교과서·실험재료 (발행사 이름만 걸림)"
    return ""


def review_decision(name, counterpart="", source="s2b"):
    name = name or ""
    vendor = re.sub(r"주식회사|\(주\)|㈜|\s+", "", counterpart or "")
    if source == "g2b" and REVIEW_G2B_AIEP_RE.search(name):
        return "aiep", ""
    for key, pattern in REVIEW_NAMED_TYPES:
        if pattern.search(name):
            return key, ""
    false_keyword = review_false_keyword(name)
    for label, pattern in REVIEW_EXCLUDE_GROUPS:
        if pattern.search(name):
            return "", false_keyword or label
    for key, vendor_pattern, name_pattern in REVIEW_VENDOR_TYPES:
        if vendor and vendor_pattern.search(vendor) and (name_pattern is None or name_pattern.search(name)):
            return key, ""
    instruction = bool(REVIEW_INSTRUCTION_RE.search(name)) and not REVIEW_PURCHASE_PHRASE_RE.search(name)
    for key, pattern in REVIEW_GENERIC_TYPES:
        if instruction and key in ("teacherAi", "courseware", "tool"):
            continue
        if pattern.search(name):
            return (key, "") if key else ("", REVIEW_DEVICE_EXCLUDE_LABEL)
    if false_keyword:
        return "", false_keyword
    if instruction:
        return "", REVIEW_INSTRUCTION_LABEL
    return "", ""


# 유형 키워드가 있어도 빼는 계약 — 시상품·가구, 행사 운영물품, 내용 없는 운영비 지출 (2026-12-09). 계약에만 쓴다.
#   contract_noise_reason(계약명, 계약대상자) -> 제외 사유 또는 ""
CONTRACT_PRIZE_RE = re.compile(r"시상|상품권|격려품")
CONTRACT_FURNITURE_RE = re.compile(r"가구|(?<![창회])의자")
# 행사 낱말 + 물품·용품: "수학 한마당 운영 물품 구입", "텀블러(해커톤 물품)". 제품 이름이 있으면 남긴다 ("해커톤 물품 구입(딜라이텍스 에듀)")
CONTRACT_EVENT_WORD_RE = re.compile(r"한마당|해커톤|아이디어톤|박람회|축전|워크숍|워크샵|설명회|부스(?!트)")
CONTRACT_EVENT_SUPPLY_RE = re.compile(r"물품|용품|시상품")
# "○○ 프로그램 운영비": 무엇을 샀는지 알 수 없는 지출. 구독·이용료·코스웨어·에듀테크가 함께 있거나, 제품 키워드(제미나이·패들렛 등)로
# 유형이 정해졌거나, 계약대상자가 코스웨어 업체면 남긴다.
CONTRACT_OPERATING_COST_KEEP_RE = re.compile(r"구독|이용료|사용료|이용권|라이선스|라이센스|코스웨어|에듀테크")


# 전체 검토(2026-12-09): 일반 낱말("두드림"·"연수"·"물품") 하나로 유형이 정해진 계약 가운데 교육 제품 구매가 아닌 것.
#   - 두드림학교 심리상담·진단검사·학습코칭·운영물품 (온라인 학습·코스웨어·문제집을 사는 것은 남긴다)
#   - 연수 운영물품·연수용품
#   - "물품"으로 기타기기가 된 계약 중 늘봄·유치원 물품, 체육·홍보·문구·소모품 등
#   - 낱말 오탐: 셔틀콕(LAISICAR 의 AR), 근골격계 위험성 "평가", 회의장 대관, 달달빙수, 한줌 견과 등
CONTRACT_FALSE_WORD_RE = re.compile(
    r"근골격계|위험성 평가|대관(?!령)|견과|빙수|셔틀콕|제세동기|심장충격기|성격평가|질문지|휠체어|레코딩부스|플로터잉크|원목악기|음주측정기|박리|왁싱"
    r"|복합기|소리집음기|핸드타올|스터디 플래너|문구류")
CONTRACT_DODREAM_KEEP_RE = re.compile(r"온라인|코스웨어|구독|이용권|에듀테크|문제집")
CONTRACT_TRAINING_SUPPLY_RE = re.compile(r"용품|물품|소모품|토너|대관")
CONTRACT_GOODS_NOISE_RE = re.compile(
    r"스포츠|체육|홍보|음악과|악기|의상|늘봄|돌봄|유치원|간식|생수|색종이|포스트잇|연습장|테이프|토너|복사용지|건전지|사무용품|소모품|청소|위생|벽시계|탁자|칠판|텀블러|선물|기념"
    r"|우산|수건|타월|볼펜|사인펜|스티커|파일|바구니|문구|핸드타올|플래너|이어폰|케이블|프리젠터|레이저포인터|특강|힐링|카페|공예|요리|미술|사진|현수막|명찰|상담|심리|WEE|위클래스")


# 강사·업체가 학교에 와서 하는 프로그램·교육 운영 (2026-12-09 전체 검토 1번).
#   "AI중점학교 프로그램 운영 계약", "유치원 방과후 특성화프로그램 영어 계약", "코딩교육 프로그램 운영", "AI 진로 프로그램 운영"
# "프로그램"(보조 규칙) 또는 "코딩"·"메이커"·"드론" 하나로 유형이 정해졌고, 운영·교육 표현이 있으며, 구입·구독·이용 같은 구매 표현이 없을 때만 뺀다.
# 제품 이름이 있거나 계약대상자가 코스웨어 업체·유통사·제품 업체면 남긴다 (소프트웨어일 수 있다).
CONTRACT_PROGRAM_OPERATE_RE = re.compile(
    r"운영|특성화|방과후|교육$|교육 ?(계약|견적|실시|비)|실시$|수업 ?(견적|계약)?$|활동$|교실|올림픽|챌린지|특강|진로탐색|상담|캠프|데이 |멘토링|코칭|치료|강좌|동아리$")
CONTRACT_PROGRAM_PURCHASE_RE = re.compile(
    r"구입|구매|구독|이용|사용|라이선스|라이센스|계정|소프트웨어|(?<![A-Za-z])SW(?![A-Za-z])|앱|플랫폼|솔루션|콘텐츠|컨텐츠|코스웨어|에듀테크|온라인|학습지원|보관함")
CONTRACT_PROGRAM_GOODS_RE = re.compile(
    r"세트|키트|KIT|로봇|보드|드론|교구|외 ?\d+종|패키지|블록|카드|물품|RC카|마이크로비트|라즈베리|햄스터|아이온|번들|벌크|단품|확장팩|LEGO|레고|부스|장비|교재|용품|픽시케이드")
CONTRACT_PROGRAM_KEEP_VENDOR_RE = re.compile(r"테크빌|화이트소프트|바이브온|리프레쉬업")


def is_operated_program(name, counterpart=""):
    name = name or ""
    _key, basis = purchase_type_basis(name)
    if basis not in ("프로그램", "코딩", "메이커", "드론"):
        return False
    if not CONTRACT_PROGRAM_OPERATE_RE.search(name) or CONTRACT_PROGRAM_PURCHASE_RE.search(name):
        return False
    if basis != "프로그램" and CONTRACT_PROGRAM_GOODS_RE.search(name):
        return False
    if any(pattern.search(name) for _type, pattern in REVIEW_NAMED_TYPES):
        return False
    vendor = counterpart or ""
    if is_review_courseware_vendor(vendor) or CONTRACT_PROGRAM_KEEP_VENDOR_RE.search(vendor) or any(d in vendor for d in DISTRIBUTOR_VENDORS):
        return False
    return True


def purchase_type_basis(name):
    # 키워드·보조 규칙이 계약명의 어느 낱말로 유형을 정했는지: (유형 key, 낱말). 정해지지 않으면 ("", "")
    text = normalize_search_text(name)
    generic = False
    for purchase_type in PURCHASE_TYPES:
        for keyword in purchase_type["keywords"]:
            if normalize_search_text(keyword) in text:
                if purchase_type["key"] == "courseware" and keyword in ("코스웨어", "AI 코스웨어"):
                    generic = True
                if purchase_type["key"] != "courseware" or keyword != "코스웨어":
                    return purchase_type["key"], keyword
    if generic:
        return "courseware", "코스웨어"
    key = fallback_purchase_type_key(name)
    if key:
        for word in FALLBACK_COURSEWARE_STRONG + FALLBACK_ETC_DEVICE + FALLBACK_COURSEWARE_WEAK:
            if word in text:
                return key, word
    return "", ""


def is_review_courseware_vendor(counterpart):
    vendor = re.sub(r"주식회사|\(주\)|㈜|\s+", "", counterpart or "")
    return bool(vendor) and any(key == "courseware" and pattern.search(vendor) for key, pattern, _name in REVIEW_VENDOR_TYPES)


def contract_noise_reason(name, counterpart=""):
    name = name or ""
    if CONTRACT_EVENT_EXCLUDE_RE.search(name):
        return "성과보고회·공유회·발표회"
    if is_consigned_program(name):
        return "프로그램·교육 운영 위탁"
    if CONTRACT_PRIZE_RE.search(name):
        return "시상품·상품권"
    if CONTRACT_FURNITURE_RE.search(name):
        return "가구·의자"
    if re.search(r"한마당 ?운영$", name) or (
            CONTRACT_EVENT_WORD_RE.search(name) and CONTRACT_EVENT_SUPPLY_RE.search(name)
            and not any(pattern.search(name) for _key, pattern in REVIEW_NAMED_TYPES)):
        return "행사 운영·운영물품"
    if ("운영비" in name and not CONTRACT_OPERATING_COST_KEEP_RE.search(name)
            and classify_purchase_type_key(name) in CONTRACT_CONSIGN_TYPES + ("service",)
            and not is_review_courseware_vendor(counterpart)):
        return "내용 없는 운영비 지출"
    if CONTRACT_FALSE_WORD_RE.search(name):
        return "검색어·유형 낱말 오탐"
    _key, basis = purchase_type_basis(name)
    if basis == "두드림" and not CONTRACT_DODREAM_KEEP_RE.search(name) and not is_review_courseware_vendor(counterpart):
        return "두드림학교 상담·검사·프로그램·물품"
    if basis == "연수" and CONTRACT_TRAINING_SUPPLY_RE.search(name):
        return "연수 운영물품·연수용품"
    if basis == "물품" and CONTRACT_GOODS_NOISE_RE.search(name) and not any(pattern.search(name) for _type, pattern in REVIEW_NAMED_TYPES):
        return "기타기기(물품) 중 무관한 품목"
    if is_operated_program(name, counterpart):
        return "강사·업체가 와서 하는 프로그램·교육 운영"
    return ""


def is_irrelevant_uncategorized(name, counterpart="", source="s2b", institution=""):
    # institution을 주면 시도교육청 플랫폼(AIEP) 계약은 빼지 않는다
    if is_vendor_courseware(counterpart) or is_sido_office_platform(name, institution):
        return False
    if contract_noise_reason(name, counterpart):
        return True
    if classify_purchase_type_key(name) != "uncategorized" or fallback_purchase_type_key(name):
        return False
    if UNCATEGORIZED_EXCLUDE_RE.search(name or ""):
        return True
    return bool(review_decision(name, counterpart, source)[1])


def build_purchase_type_overrides(records):
    # records: (레코드 id, 계약명, 발주 기관[, 계약대상자[, source]]) 목록 -> {레코드 id: 유형 key}.
    # 페이지 스크립트의 PURCHASE_TYPE_OVERRIDES로 실린다 (분류할 때 가장 먼저 본다).
    overrides = {}
    for record in records:
        record_id, name, institution = record[0], record[1], record[2]
        counterpart = record[3] if len(record) > 3 else ""
        source = record[4] if len(record) > 4 else "s2b"
        if not record_id:
            continue
        keyword_type = classify_purchase_type_key(name)
        if is_sido_office_platform(name, institution):
            if keyword_type != "aiep":
                overrides[str(record_id)] = "aiep"
            continue
        if keyword_type != "uncategorized":
            continue
        key = fallback_purchase_type_key(name) or review_decision(name, counterpart, source)[0]
        if key:
            overrides[str(record_id)] = key
    overrides.update(PURCHASE_TYPE_MANUAL_OVERRIDES)
    return overrides


def extra_purchase_type_pairs():
    # 통합 페이지에는 싣지 않지만 영업관리 화면이 같은 규칙으로 분류하는 레코드 (나라장터 발주계획·공공기관 건, 학교장터 공고)
    pairs = []
    for file_name, source in (("g2b_cumulative.json", "g2b"), ("s2b_notices.json", "s2b")):
        try:
            with open(os.path.join(APP_DIR, file_name), "r", encoding="utf-8") as file:
                records = json.load(file).get("records", [])
        except Exception:
            continue
        pairs.extend((record.get("id", ""), record.get("name", ""), record.get("institution", ""), record.get("counterpart", ""), source) for record in records)
    return pairs

# ---------------------------------------------------------------------------
# 업체 정리 규칙 (대시보드 업체 통계의 정본). 페이지 스크립트의 같은 이름 변수로 그대로 실린다.
# ---------------------------------------------------------------------------
# 계약명에 이 제품이 있으면 계약대상자가 누구든 그 업체 매출로 본다 (keepVendors는 예외)
VENDOR_ALIAS_RULES = [{"keywords": ["스쿨플랫", "매쓰플랫"], "vendor": "(주)프리윌린", "keepVendors": ["위멘토피아", "에누마코리아", "팀플백"]}]
# 확실한 유통사: 이 업체가 계약대상자이면 계약명의 제품을 만든 제조사 매출로 집계한다
# (제품이 없거나 제조사가 둘 이상이거나 '외 N종/건'처럼 여러 상품이 묶인 계약명이면 유통사 그대로).
DISTRIBUTOR_VENDORS = ["나이스쿨", "교육의정석", "올댓스쿨", "아이티존", "엘위드"]
# 코스웨어 유형 계약만 제품 제조사로 귀속하는 유통사 (그 밖의 유형은 해당 업체 매출 그대로)
TYPED_DISTRIBUTORS = [{"vendor": "테크빌교육", "type": "courseware"}]
# 제품 키워드 -> 제조사
PRODUCT_MAKERS = [
    {"keywords": ["초코클래스", "초코팝", "달달"], "maker": "(주)미래엔"},
    {"keywords": ["토도"], "maker": "주식회사 에누마코리아"},
    {"keywords": ["아이스크림홈런", "홈런", "스쿨런"], "maker": "(주)아이스크림에듀"},
    {"keywords": ["기출탭탭", "비상교육"], "maker": "(주)비상교육"},
    {"keywords": ["스마트올"], "maker": "(주)웅진씽크빅"},
    {"keywords": ["리딩앤"], "maker": "(주)아이포트폴리오"},
    {"keywords": ["자작자작"], "maker": "(주)팀플백"},
    {"keywords": ["클래스팅"], "maker": "주식회사 씨티"},
    {"keywords": ["플랭"], "maker": "주식회사 플랭"},
    {"keywords": ["지니아", "천재교과서", "밀크T"], "maker": "(주) 천재교과서"},
    {"keywords": ["천재교육"], "maker": "(주)천재교육"},
    {"keywords": ["스쿨플랫", "매쓰플랫"], "maker": "(주)프리윌린"},
    {"keywords": ["마타수학"], "maker": "마타에듀 주식회사"},
    {"keywords": ["원아워"], "maker": "주식회사 제로엑스플로우"},
    {"keywords": ["코들", "Codle"], "maker": "주식회사 팀모노리스"},
    {"keywords": ["알공"], "maker": "주식회사 디엔소프트"},
    {"keywords": ["매쓰홀릭", "홀링"], "maker": "주식회사 매쓰홀릭"},
    {"keywords": ["아이글", "AiGLE"], "maker": "주식회사 네오랩컨버전스"},
]


def distributor_maker(normalized_name):
    # 페이지 스크립트의 distributorMaker와 같다: 계약명에서 제조사가 하나로 정해질 때만 그 제조사
    if re.search(r"외[0-9]+(종|건)", normalized_name):
        return ""
    found = []
    for rule in PRODUCT_MAKERS:
        if any(normalize_search_text(keyword) in normalized_name for keyword in rule["keywords"]) and rule["maker"] not in found:
            found.append(rule["maker"])
    return found[0] if len(found) == 1 else ""


def vendor_alias(name, counterpart, type_key, vendor_canonical):
    # 페이지 스크립트의 vendorAlias와 같다: 통계에서 쓰는 업체명 (유통사 -> 제조사, 표기 통일).
    # type_key는 그 계약의 최종 구매 유형, vendor_canonical은 build_vendor_canonical()의 결과.
    text = normalize_search_text(name)
    own = normalize_search_text(counterpart)
    base = counterpart
    is_distributor = any(normalize_search_text(vendor) in own for vendor in DISTRIBUTOR_VENDORS) or any(
        normalize_search_text(rule["vendor"]) in own and type_key == rule["type"] for rule in TYPED_DISTRIBUTORS)
    if is_distributor:
        base = distributor_maker(text) or counterpart
    else:
        for rule in VENDOR_ALIAS_RULES:
            if base != counterpart:
                break
            for keyword in rule["keywords"]:
                if keyword in text:
                    if not any(normalize_search_text(vendor) in own for vendor in rule.get("keepVendors", [])):
                        base = rule["vendor"]
                    break
    return vendor_canonical.get(base, base)


def final_purchase_type_key(record_id, name, institution, counterpart, source="s2b"):
    # 대시보드(페이지 스크립트의 classifyPurchaseType)가 최종으로 정하는 구매 유형과 같은 값.
    # 순서: 손으로 정한 유형 -> 업체로 정한 코스웨어(미래엔·씨티) -> 시도교육청 플랫폼(AIEP) -> 키워드 -> 보조 규칙
    record_id = str(record_id or "")
    if record_id in PURCHASE_TYPE_MANUAL_OVERRIDES:
        return PURCHASE_TYPE_MANUAL_OVERRIDES[record_id]
    if source != "g2b" and is_vendor_courseware(counterpart) and not any(
            normalize_search_text(keyword) in normalize_search_text(name) for keyword in VENDOR_COURSEWARE_AIDT_KEYWORDS):
        return "courseware"
    if is_sido_office_platform(name, institution):
        return "aiep"
    key = classify_purchase_type_key(name)
    if key != "uncategorized":
        return key
    return fallback_purchase_type_key(name) or review_decision(name, counterpart, source)[0] or "uncategorized"

GEO_FIELDS = ("region", "region_status", "region_source", "region_candidates", "support_office", "subregion")


def to_cumulative_record(result, date_from, date_to, imported_at, resolve_geo=True):
    institution = result.get("계약기관", "")
    record = {
        "id": stable_id(result),
        "tender_no": result.get("계약번호", ""),
        "contract_name": result.get("계약명", ""),
        "institution": institution,
        "counterpart": result.get("계약대상자", ""),
        "amount": result.get("금액", ""),
        "contract_date": result.get("계약체결일", ""),
        "keywords": result.get("매칭키워드", []),
        "link": result.get("링크", ""),
        "search_period_from": display_date(date_from),
        "search_period_to": display_date(date_to),
        "last_imported_at": imported_at,
        "school_level": school_level(institution),
        "school_type": school_type(institution),
    }
    if not resolve_geo:
        return record
    record.update(resolve_region(institution))
    record["support_office"] = infer_support_office(record.get("region", ""), institution, record.get("region_candidates", []), record.get("business_place", ""))
    record["region"], record["support_office"] = normalize_record_region_support(record.get("region", ""), record.get("support_office", ""))
    record["subregion"] = infer_subregion(record.get("region", ""), record.get("support_office", ""), institution, record.get("region_candidates", []), record.get("business_place", ""))
    record["region"], record["subregion"] = consolidate_gwangju_region(record.get("region", ""), record.get("subregion", ""))
    return record


def update_cumulative_json(results, date_from, date_to):
    imported_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    data = load_cumulative_json()
    by_id = {}

    for old in data.get("records", []):
        record_id = old.get("id") or old.get("tender_no") or stable_id({
            "계약명": old.get("contract_name", ""),
            "계약기관": old.get("institution", ""),
            "계약대상자": old.get("counterpart", ""),
            "금액": old.get("amount", ""),
            "계약체결일": old.get("contract_date", ""),
        })
        old["id"] = record_id
        old.setdefault("keywords", [])
        old.setdefault("first_imported_at", old.get("last_imported_at", imported_at))
        old.setdefault("import_count", 1)
        old.setdefault("school_level", school_level(old.get("institution", "")))
        old["school_type"] = school_type(old.get("institution", ""))
        old.setdefault("region", "")
        old.setdefault("region_status", "")
        old.setdefault("region_source", "")
        old.setdefault("region_candidates", [])
        old.setdefault("support_office", infer_support_office(old.get("region", ""), old.get("institution", ""), old.get("region_candidates", []), old.get("business_place", "")))
        old["region"], old["support_office"] = normalize_record_region_support(old.get("region", ""), old.get("support_office", ""))
        # 새로 계산한 세부지역이 비어 있으면 기존 값을 유지한다 (전남으로 합쳐진 광주 세부지역이 재실행마다 지워지는 것 방지).
        old["subregion"] = infer_subregion(old.get("region", ""), old.get("support_office", ""), old.get("institution", ""), old.get("region_candidates", []), old.get("business_place", "")) or old.get("subregion", "")
        old["region"], old["subregion"] = consolidate_gwangju_region(old.get("region", ""), old.get("subregion", ""))
        by_id[record_id] = old

    added = 0
    updated = 0
    for result in results:
        existing = by_id.get(stable_id(result))
        # 이미 지역이 확정된 기존 레코드는 재수집해도 지역 조회(NEIS)를 다시 하지 않는다.
        skip_geo = bool(existing and existing.get("region"))
        incoming = to_cumulative_record(result, date_from, date_to, imported_at, resolve_geo=not skip_geo)
        existing = by_id.get(incoming["id"])
        if not existing:
            incoming["first_imported_at"] = imported_at
            incoming["import_count"] = 1
            by_id[incoming["id"]] = incoming
            added += 1
            continue

        keywords = sorted(set(existing.get("keywords", [])) | set(incoming.get("keywords", [])))
        first_imported_at = existing.get("first_imported_at") or imported_at
        import_count = int(existing.get("import_count") or 0) + 1
        # 지역 필드는 기존 값이 비어 있고 새로 얻은 값이 있을 때만 채운다 (조회 실패로 기존 값이 지워지는 것 방지).
        geo = {key: incoming.pop(key) for key in GEO_FIELDS if key in incoming}
        existing.update(incoming)
        if geo.get("region") and not existing.get("region"):
            existing.update(geo)
        existing["keywords"] = keywords
        existing["first_imported_at"] = first_imported_at
        existing["import_count"] = import_count
        updated += 1

    records = sorted(
        by_id.values(),
        key=lambda row: (row.get("contract_date", ""), row.get("last_imported_at", ""), row.get("contract_name", "")),
        reverse=True,
    )
    backfill_record_subregions(records)
    payload = {
        "exported_at": imported_at,
        "meta": {
            "lastImportedAt": imported_at,
            "lastSearchPeriod": date_from + "~" + date_to,
            "total": len(records),
        },
        "records": records,
    }
    with open(CUMULATIVE_JSON_FILE, "w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)

    print("[json] saved: " + CUMULATIVE_JSON_FILE)
    print("[json] added " + str(added) + ", updated " + str(updated) + ", total " + str(len(records)))
    return payload



def get_holidays(year, months=None):
    holidays = set()
    try:
        url = "https://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService/getRestDeInfo"
        for month in (months or range(1, 13)):
            params = {
                "serviceKey": HOLIDAY_API_KEY,
                "solYear": str(year),
                "solMonth": str(month).zfill(2),
                "numOfRows": "20",
                "_type": "json",
            }
            response = requests.get(url, params=params, timeout=3)
            data = response.json()
            items = data.get("response", {}).get("body", {}).get("items", {})
            if not items:
                continue
            item_list = items.get("item", [])
            if isinstance(item_list, dict):
                item_list = [item_list]
            for item in item_list:
                locdate = str(item.get("locdate", ""))
                if locdate:
                    holidays.add(locdate)
    except Exception as exc:
        print("[holiday] API error: " + str(exc))
    return holidays


def previous_workday_range(today=None):
    today = today or datetime.now()
    date_to = today - timedelta(days=1)
    month_map = {today.year: {today.month, date_to.month}}
    if date_to.year != today.year:
        month_map.setdefault(date_to.year, set()).add(date_to.month)
    holidays = set()
    for year, months in month_map.items():
        holidays |= get_holidays(year, sorted(months))
    if today.month == 1:
        holidays |= get_holidays(today.year - 1, [12])
    if today.month == 12:
        holidays |= get_holidays(today.year + 1, [1])

    cursor = date_to
    date_from = date_to
    for _ in range(14):
        locdate = cursor.strftime("%Y%m%d")
        if cursor.weekday() < 5 and locdate not in holidays:
            date_from = cursor
            break
        cursor -= timedelta(days=1)
    return date_from.strftime("%Y-%m-%d"), date_to.strftime("%Y-%m-%d"), sorted(holidays)
def esc(value):
    return html.escape(str(value or ""), quote=True)


G2B_CUMULATIVE_FILE = os.path.join(APP_DIR, "g2b_cumulative.json")
G2B_KIND_LABELS = {"contract": "계약", "bid": "입찰공고", "award": "낙찰"}


def load_g2b_rows():
    # 나라장터 누적(g2b_cumulative.json)을 학교장터 행과 같은 모양으로 바꿔 통합 페이지에 싣는다.
    if not os.path.exists(G2B_CUMULATIVE_FILE):
        return []
    try:
        with open(G2B_CUMULATIVE_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
    except Exception as exc:
        print("[html] 나라장터 누적 파일을 읽지 못해 통합에서 제외합니다: " + str(exc))
        return []
    rows = []
    for record in data.get("records", []):
        institution = record.get("institution") or record.get("contract_institution") or ""
        school_hint = record.get("school_name") or institution
        kind = record.get("source", "contract")
        if kind not in G2B_KIND_LABELS:
            continue  # 발주계획 등은 통합 페이지에 싣지 않는다 (g2b.html과 영업관리 화면에서 본다)
        if record.get("public_org"):
            continue  # 지자체·공공기관 학습 사업은 교육기관 매출 집계에서 뺀다 (영업관리 화면에서 따로 본다)
        rows.append({
            "id": record.get("id", ""),
            "tender_no": record.get("id", ""),
            "source": "g2b",
            "g2b_kind": kind,
            "g2b_label": G2B_KIND_LABELS.get(kind, kind),
            "contract_name": record.get("name", ""),
            "institution": institution,
            "school_name_hint": school_hint,
            "counterpart": record.get("counterpart", ""),
            "amount": record.get("amount", ""),
            "contract_date": record.get("date", ""),
            "keywords": record.get("keywords", []),
            "link": record.get("link", ""),
            "school_level": record.get("school_level", ""),
            "school_type": school_type(school_hint),
            "region": record.get("region", ""),
            "region_status": "direct" if record.get("region") else "",
            "region_source": "institution_name",
            "region_candidates": [],
            "support_office": "",
            "subregion": "",
            "method": record.get("method", ""),
            "category": record.get("category", ""),
        })
    return rows


def build_cumulative_html(data):
    records = data.get("records", [])
    backfill_record_subregions(records)
    for row in records:
        row.setdefault("source", "s2b")
    g2b_rows = load_g2b_rows()
    source_counts = {"s2b": len(records), "g2b": len(g2b_rows)}
    g2b_kind_counts = {"contract": 0, "bid": 0, "award": 0}
    for row in g2b_rows:
        g2b_kind_counts[row.get("g2b_kind", "contract")] = g2b_kind_counts.get(row.get("g2b_kind", "contract"), 0) + 1
    records = records + g2b_rows
    exported_at = data.get("exported_at") or datetime.now().strftime("%Y-%m-%d %H:%M")
    ref_url = LIST_URL + "?forwardName=list03"
    # 광주는 전남과 통합돼 더 이상 독립된 선택지가 아니다(세부지역 "광주"로 표시됨)
    regions = ["서울", "부산", "대구", "인천", "대전", "울산", "세종", "경기", "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주"]
    default_date_from, default_date_to, holidays = previous_workday_range()
    default_range_label = default_date_from if default_date_from == default_date_to else default_date_from + " ~ " + default_date_to

    def amount_number(value):
        digits = re.sub(r"[^0-9]", "", str(value or ""))
        return int(digits or "0")


    all_keywords = []
    for keyword in KEYWORDS:
        if any(keyword in row.get("keywords", []) for row in records):
            all_keywords.append(keyword)

    # 행 HTML은 목록에 모았다가 한 번에 합친다 (문자열에 2만 건을 계속 이어 붙이면 건수가 늘수록 급격히 느려진다)
    row_parts = []
    default_visible_count = len(records)
    for index, row in enumerate(records, 1):
        keywords = row.get("keywords", [])
        keywords_joined = ",".join(keywords)
        contract_date = row.get("contract_date", "")
        on_first_page = index <= 20
        display_number = str(index) if on_first_page else ""
        row_display_attr = "" if on_first_page else ' style="display:none"'
        tag_html = "".join('<span class="tag">' + esc(keyword) + "</span>" for keyword in keywords)
        contract_name_raw = row.get("contract_name", "")
        contract_name = esc(contract_name_raw)
        if row.get("link"):
            name_html = (
                '<a href="' + esc(row.get("link")) + '" target="_blank" rel="noopener" '
                'class="contract-link">' + contract_name + " &#8599;</a>"
            )
        else:
            name_html = contract_name

        record_id = esc(row.get("id") or row.get("tender_no") or str(index))
        if row.get("source") == "g2b":
            name_html = '<span class="tag src-badge">나라장터 · ' + esc(row.get("g2b_label", "")) + (' · ' + esc(row.get("method")) if row.get("method") else '') + '</span> ' + name_html
        search_text = " ".join(
            [
                row.get("contract_name", ""),
                row.get("institution", ""),
                row.get("counterpart", ""),
            ]
        )
        region, support_office = normalize_record_region_support(row.get("region", ""), row.get("support_office", ""))
        candidates = [normalize_region_candidate(candidate) for candidate in (row.get("region_candidates", []) or [])]
        support_by_region = {}
        subregion_by_region = {}
        for candidate in candidates:
            candidate_region = candidate.get("region", "")
            candidate_support = candidate.get("support_office", "")
            if candidate_region and candidate_support:
                support_by_region.setdefault(candidate_region, set()).add(candidate_support)
                label = infer_subregion(candidate_region, candidate_support, row.get("institution", ""), [candidate], row.get("business_place", ""))
                if label:
                    subregion_by_region.setdefault(candidate_region, set()).add(label)
        support_by_region = {
            candidate_region: sorted(values)[0]
            for candidate_region, values in support_by_region.items()
            if len(values) == 1
        }
        subregion_by_region = {
            candidate_region: sorted(values)[0]
            for candidate_region, values in subregion_by_region.items()
            if len(values) == 1
        }
        support_json = json.dumps(support_by_region, ensure_ascii=False)
        subregion_json = json.dumps(subregion_by_region, ensure_ascii=False)
        subregion = row.get("subregion", "") or infer_subregion(region, support_office, row.get("institution", ""), candidates, row.get("business_place", ""))
        if region:
            region_html = '<span class="region-text fixed-region" data-region-id="' + record_id + '">' + esc(region) + '</span>'
        else:
            options_html = '<option value="">지역 선택</option>'
            seen_options = set()
            for candidate in candidates:
                cand_region = candidate.get("region", "")
                if not cand_region:
                    continue
                label_parts = [cand_region]
                school_name = candidate.get("school_name", "")
                district = candidate.get("district", "")
                address = candidate.get("address", "")
                if school_name:
                    label_parts.append(school_name)
                if district:
                    label_parts.append(district)
                elif address:
                    label_parts.append(address)
                label = " · ".join(label_parts)
                key = cand_region + "|" + label
                if key in seen_options:
                    continue
                seen_options.add(key)
                options_html += '<option value="' + esc(cand_region) + '">' + esc(label) + '</option>'
            if candidates:
                options_html += '<option value="" disabled>──────────</option>'
            for region_name in regions:
                if region_name not in [candidate.get("region", "") for candidate in candidates]:
                    options_html += '<option value="' + esc(region_name) + '">' + esc(region_name) + '</option>'
            region_html = (
                '<div class="region-editor" data-region-id="' + record_id + '">'
                '<select class="region-select" aria-label="지역 선택">' + options_html + '</select>'
                '<button type="button" class="region-save" onclick="saveRegion(this)">저장</button>'
                '</div>'
            )

        school_type_value = row.get("school_type", "") or school_type(row.get("institution", ""))
        row_parts.append(
            '<tr data-record-id="' + record_id + '" data-source="' + esc(row.get("source", "s2b")) + '" data-g2b-kind="' + esc(row.get("g2b_kind", "")) + '" data-keywords="' + esc(keywords_joined) + '" data-contract-name="' + esc(contract_name_raw) + '" data-search-text="' + esc(search_text) + '" data-level="' + esc(row.get("school_level", "")) + '" data-contract-date="' + esc(contract_date) + '" data-counterpart="' + esc(row.get("counterpart", "") or "미지정") + '" data-school-category="' + esc(school_category(row.get("school_name_hint") or row.get("institution", ""))) + '" data-school-type="' + esc(school_type_value) + '" data-subregion="' + esc(subregion or "미지정") + '"' + row_display_attr + '>'
            '<td class="tc select-cell"><input type="checkbox" class="row-check" aria-label="삭제할 공고 선택"></td>'
            '<td class="tc row-no">' + display_number + '</td>'
            '<td>' + name_html + '</td>'
            '<td class="tc region-cell">' + region_html + '</td>'
            '<td class="subregion-cell" data-original-subregion="' + esc(subregion or "미지정") + '" data-subregion-by-region="' + esc(subregion_json) + '">' + esc(subregion or "미지정") + '</td>'
            '<td class="tc school-type-cell">' + esc(school_type_value or "일반") + '</td>'
            '<td>' + esc(row.get("institution", "")) + '</td>'
            '<td>' + esc(row.get("counterpart", "")) + '</td>'
            '<td class="tr">' + esc(row.get("amount", "")) + '</td>'
            '<td class="tc">' + esc(row.get("contract_date", "")) + '</td>'
            '</tr>\n'
        )
    rows_html = "".join(row_parts)

    keyword_buttons = (
        '<button class="btn active" data-kind="keyword" data-filter-value="all" onclick="filterTable(this,\'keyword\',\'all\')">'
        '전체 <span class="cnt">' + str(len(records)) + '</span></button>\n'
    )
    KEYWORD_VISIBLE = 8
    for index, keyword in enumerate(all_keywords):
        count = sum(1 for row in records if keyword in row.get("keywords", []))
        if index == KEYWORD_VISIBLE:
            keyword_buttons += '<span id="kw-more" style="display:none">'
        keyword_buttons += (
            '<button class="btn" data-kind="keyword" data-filter-value="' + esc(keyword) + '" onclick="filterTable(this,\'keyword\',\'' + esc(keyword) + '\')">'
            + esc(keyword) + ' <span class="cnt">' + str(count) + '</span></button>\n'
        )
    if len(all_keywords) > KEYWORD_VISIBLE:
        hidden = len(all_keywords) - KEYWORD_VISIBLE
        keyword_buttons += '</span><button type="button" class="btn kw-toggle" data-label-closed="더 보기 (' + str(hidden) + ')" onclick="toggleKeywordMore(this)">더 보기 (' + str(hidden) + ')</button>\n'

    dashboard_records = []
    for row in records:
        support_by_region = {}
        subregion_by_region = {}
        for candidate in [normalize_region_candidate(candidate) for candidate in (row.get("region_candidates", []) or [])]:
            candidate_region = candidate.get("region", "")
            candidate_support = candidate.get("support_office", "")
            if candidate_region and candidate_support:
                support_by_region.setdefault(candidate_region, set()).add(candidate_support)
                label = infer_subregion(candidate_region, candidate_support, row.get("institution", ""), [candidate], row.get("business_place", ""))
                if label:
                    subregion_by_region.setdefault(candidate_region, set()).add(label)
        support_by_region = {candidate_region: sorted(values)[0] for candidate_region, values in support_by_region.items() if len(values) == 1}
        subregion_by_region = {candidate_region: sorted(values)[0] for candidate_region, values in subregion_by_region.items() if len(values) == 1}
        record_region, record_support = normalize_record_region_support(row.get("region", ""), row.get("support_office", ""))
        subregion = row.get("subregion", "") or infer_subregion(record_region, record_support, row.get("institution", ""), row.get("region_candidates", []), row.get("business_place", ""))
        dashboard_records.append({"id": row.get("id") or row.get("tender_no", ""), "name": row.get("contract_name", ""), "counterpart": row.get("counterpart", "") or "미지정", "amount": amount_number(row.get("amount", "")), "contractDate": row.get("contract_date", ""), "region": record_region or "미지정", "subregion": subregion or "미지정", "supportOffice": record_support or "미지정", "supportByRegion": support_by_region, "subregionByRegion": subregion_by_region, "schoolCategory": school_category(row.get("school_name_hint") or row.get("institution", "")), "schoolType": row.get("school_type", "") or school_type(row.get("institution", "")), "source": row.get("source", "s2b"), "kind": row.get("g2b_kind", "")})
    dashboard_json = json.dumps(dashboard_records, ensure_ascii=False, separators=(",", ":"))
    vendor_courseware = {
        str(rec["id"]): 1 for rec in dashboard_records
        if rec["source"] != "g2b" and is_vendor_courseware(rec["counterpart"])
        and not any(re.sub(r"\s+", "", kw).lower() in re.sub(r"\s+", "", rec["name"]).lower() for kw in VENDOR_COURSEWARE_AIDT_KEYWORDS)
    }
    vendor_courseware_json = json.dumps(vendor_courseware, ensure_ascii=False, separators=(",", ":"))
    institution_by_id = {str(row.get("id") or row.get("tender_no", "")): row.get("institution", "") for row in records}
    purchase_type_overrides = build_purchase_type_overrides(
        # 업체로 코스웨어가 정해진 계약(미래엔·씨티, VENDOR_COURSEWARE_IDS)은 여기서 다른 유형으로 바꾸지 않는다
        [(rec["id"], rec["name"], institution_by_id.get(str(rec["id"]), ""), rec["counterpart"], rec["source"]) for rec in dashboard_records if str(rec["id"]) not in vendor_courseware]
        + extra_purchase_type_pairs()
    )
    purchase_type_overrides_json = json.dumps(purchase_type_overrides, ensure_ascii=False, separators=(",", ":"))
    purchase_types_json = json.dumps(PURCHASE_TYPES, ensure_ascii=False, separators=(",", ":"))
    vendor_canonical_json = json.dumps(build_vendor_canonical([rec["counterpart"] for rec in dashboard_records]), ensure_ascii=False, separators=(",", ":"))

    css = """
@font-face {
    font-family: 'Pretendard';
    src: url('https://cdn.jsdelivr.net/gh/projectnoonnu/pretendard@1.0/Pretendard-Thin.woff2') format('woff2');
    font-weight: 100;
    font-display: swap;
}

@font-face {
    font-family: 'Pretendard';
    src: url('https://cdn.jsdelivr.net/gh/projectnoonnu/pretendard@1.0/Pretendard-ExtraLight.woff2') format('woff2');
    font-weight: 200;
    font-display: swap;
}

@font-face {
    font-family: 'Pretendard';
    src: url('https://cdn.jsdelivr.net/gh/projectnoonnu/pretendard@1.0/Pretendard-Light.woff2') format('woff2');
    font-weight: 300;
    font-display: swap;
}

@font-face {
    font-family: 'Pretendard';
    src: url('https://cdn.jsdelivr.net/gh/projectnoonnu/pretendard@1.0/Pretendard-Regular.woff2') format('woff2');
    font-weight: 400;
    font-display: swap;
}

@font-face {
    font-family: 'Pretendard';
    src: url('https://cdn.jsdelivr.net/gh/projectnoonnu/pretendard@1.0/Pretendard-Medium.woff2') format('woff2');
    font-weight: 500;
    font-display: swap;
}

@font-face {
    font-family: 'Pretendard';
    src: url('https://cdn.jsdelivr.net/gh/projectnoonnu/pretendard@1.0/Pretendard-SemiBold.woff2') format('woff2');
    font-weight: 600;
    font-display: swap;
}

@font-face {
    font-family: 'Pretendard';
    src: url('https://cdn.jsdelivr.net/gh/projectnoonnu/pretendard@1.0/Pretendard-Bold.woff2') format('woff2');
    font-weight: 700;
    font-display: swap;
}

@font-face {
    font-family: 'Pretendard';
    src: url('https://cdn.jsdelivr.net/gh/projectnoonnu/pretendard@1.0/Pretendard-ExtraBold.woff2') format('woff2');
    font-weight: 800;
    font-display: swap;
}

@font-face {
    font-family: 'Pretendard';
    src: url('https://cdn.jsdelivr.net/gh/projectnoonnu/pretendard@1.0/Pretendard-Black.woff2') format('woff2');
    font-weight: 900;
    font-display: swap;
}
*{box-sizing:border-box}body{margin:0;font-family:'Pretendard','Malgun Gothic',Arial,sans-serif;font-size:13px;color:#3d453e;background:#f6f8f6}.wrap{max-width:1280px;margin:0 auto;padding:24px 16px}.header{background:#54805f;color:#fff;padding:20px 24px;border-radius:8px;margin-bottom:16px}.header h1{font-size:19px;margin:0 0 7px}.meta{font-size:12px;opacity:.88}.panel,.toolbar{background:#fff;border:1px solid #dfe8e1;border-radius:8px;margin-bottom:14px}.panel{padding:14px 16px}.panel h2{font-size:12px;color:#70807a;margin:0 0 10px}.filters,.toolbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.btn{border:1px solid #7fa88f;color:#54805f;background:#fff;border-radius:18px;padding:6px 12px;font-size:12px;cursor:pointer;font-family:inherit}.btn:hover{background:#f2f7f3}.btn.active{background:#54805f;color:#fff}.cnt{background:rgba(36,90,146,.1);border-radius:10px;padding:1px 6px;margin-left:3px}.btn.active .cnt{background:rgba(255,255,255,.25)}.summary{display:flex;justify-content:space-between;gap:12px;align-items:center;background:#fff;border:1px solid #e3ebe5;border-radius:8px;padding:12px 16px;margin-bottom:14px}.summary strong{font-size:17px;color:#c98f80}.s2b-link{color:#54805f;text-decoration:none}.toolbar{padding:10px 12px}.toolbar-spacer{flex:1}.action-btn{height:30px;border:1px solid #54805f;border-radius:6px;background:#54805f;color:#fff;font-family:inherit;font-size:12px;padding:0 10px;cursor:pointer}.action-btn.danger{border-color:#c98f80;background:#c98f80}.action-btn.secondary{background:#fff;color:#54805f}.action-btn.filter-toggle{position:relative;border-color:#54805f;background:#fff;color:#54805f}.action-btn.filter-toggle.active{background:#54805f;color:#fff;box-shadow:0 0 0 3px rgba(36,90,146,.14)}.action-btn.filter-toggle.active::before{content:'ON';font-weight:700;margin-right:5px}.filter-state{display:inline-flex;align-items:center;height:30px;border:1px solid #d8e6dc;border-radius:15px;background:#f6f9f7;color:#70807a;padding:0 10px;font-size:12px}.filter-state.active{border-color:#54805f;background:#eef4f0;color:#54805f;font-weight:600}.action-btn:hover{filter:brightness(.95)}.date-tools{gap:10px}.date-toggle{display:inline-flex;align-items:center;gap:5px;height:30px;border:1px solid #c5d6cb;border-radius:16px;padding:0 10px;background:#fff;color:#3d453e;font-size:12px}.date-toggle input{margin:0}.date-input{height:30px;border:1px solid #c2d4c8;border-radius:6px;padding:0 8px;font-family:inherit;font-size:12px}.search-input{height:30px;min-width:220px;border:1px solid #c2d4c8;border-radius:6px;padding:0 9px;font-family:inherit;font-size:12px}.range-note{font-size:12px;color:#70807a}.sync-status{font-size:12px;color:#70807a}.sync-status.ok{color:#6fa084}.sync-status.error{color:#c98f80}.table-wrap{background:#fff;border:1px solid #e3ebe5;border-radius:8px;overflow:auto;max-height:calc(100vh - 260px);min-height:260px}table{width:100%;border-collapse:collapse;min-width:1180px}thead tr{background:#54805f;color:#fff}th{position:sticky;top:0;z-index:2;background:#54805f;padding:11px 9px;font-size:12px;font-weight:600;white-space:nowrap}td{padding:10px 9px;border-bottom:1px solid #eaf1ec;vertical-align:middle}tbody tr{content-visibility:auto;contain-intrinsic-size:52px}tbody tr:hover td{background:#f6f9f7}.tc{text-align:center}.tr{text-align:right}.select-cell{width:36px}.row-no{color:#8fa096;width:42px}.contract-link{color:#4f8068;text-decoration:none}.contract-link:hover{text-decoration:underline}.tags{margin-top:5px}.tag{display:inline-block;background:#eef4f0;color:#54805f;border-radius:10px;padding:1px 7px;font-size:11px;margin:2px 3px 0 0}.region-cell{min-width:210px}.school-type-cell{min-width:62px;white-space:nowrap;color:#54805f;font-weight:600}.region-editor{display:flex;gap:6px;justify-content:center;align-items:center}.region-select{height:28px;max-width:160px;border:1px solid #c2d4c8;border-radius:6px;background:#fff;color:#3d453e;font-family:inherit;font-size:12px;padding:0 6px}.region-save{height:28px;border:1px solid #54805f;border-radius:6px;background:#54805f;color:#fff;font-family:inherit;font-size:12px;padding:0 8px;cursor:pointer}.region-save:disabled,.action-btn:disabled{opacity:.65;cursor:wait}.region-text{font-weight:600;color:#3d453e}td:nth-child(9){font-weight:600;white-space:nowrap}td:nth-child(10){font-size:12px;color:#70807a;white-space:nowrap}.no-result{text-align:center;padding:54px 20px;color:#8fa096;display:none}.pagination{display:none;flex-wrap:wrap;gap:6px;align-items:center;justify-content:center;background:#fff;border:1px solid #e3ebe5;border-radius:8px;margin-top:10px;padding:10px}.pagination-top{position:sticky;top:0;z-index:5;margin-top:0;margin-bottom:10px;box-shadow:0 2px 8px rgba(36,90,146,.12)}.pagination-bottom{margin-top:10px}.page-btn{min-width:30px;height:30px;border:1px solid #c5d6cb;border-radius:6px;background:#fff;color:#3d453e;font-family:inherit;font-size:12px;cursor:pointer}.page-btn:hover{background:#f2f7f3}.page-btn.active{border-color:#54805f;background:#54805f;color:#fff}.page-btn:disabled{opacity:.45;cursor:not-allowed}.page-info{font-size:12px;color:#70807a;margin-left:4px}.footer{text-align:center;color:#99a89e;font-size:11px;margin-top:18px}@media(max-width:720px){.wrap{padding:12px 8px}.header{padding:16px}.summary,.toolbar{align-items:flex-start;flex-direction:column}.panel{padding:12px}.table-wrap{max-height:calc(100vh - 220px)}.btn{padding:6px 10px}.region-editor{flex-direction:column}.region-select,.region-save{width:100%;max-width:none}}
""".strip()
    css += """
.admin-only{display:none!important}body.admin .admin-only{display:inline-flex!important}body:not(.admin) .select-cell{display:none}th.sortable{cursor:pointer;user-select:none}th.sortable:hover{background:#4a6b57}th.sorted{background:#3d5c49}.sort-mark{font-size:10px;opacity:.9}.amount-strong{color:#54805f}.page-size{font-size:12px;color:#70807a;display:inline-flex;align-items:center;gap:6px}.page-size .dash-select{height:28px}.date-presets{display:inline-flex;gap:6px;margin-left:6px;padding-left:10px;border-left:1px solid #e3ebe5}.kw-toggle{border-style:dashed}table{min-width:980px}td{padding:8px 6px}th{padding:10px 6px}.region-cell{min-width:150px}.region-select{max-width:120px}.subregion-cell,.school-type-cell{font-size:12px}td:nth-child(10){font-size:12px}.layout{display:flex;gap:16px;align-items:flex-start}.lnb{width:208px;flex:0 0 208px;position:sticky;top:12px;background:#fff;border:1px solid #dfe8e1;border-radius:8px;padding:8px}.lnb-title{font-size:11px;color:#8fa096;margin:8px 10px 4px;letter-spacing:.02em}.lnb-item{display:flex;justify-content:space-between;align-items:center;gap:8px;width:100%;border:0;background:transparent;text-align:left;padding:9px 10px;border-radius:6px;font-family:inherit;font-size:13px;color:#3d453e;cursor:pointer}.lnb-item:hover{background:#f2f7f3}.lnb-item.active{background:#54805f;color:#fff}.lnb-item.active .cnt{background:rgba(255,255,255,.25)}.lnb-item.sub{padding-left:26px;font-size:12px}.lnb-item .cnt{margin-left:0}.lnb-link{display:block;margin:10px 10px 4px;font-size:12px;color:#54805f;text-decoration:none}.content{flex:1;min-width:0}.g2bcols-view iframe{width:100%;height:calc(100vh - 120px);min-height:520px;border:1px solid #dfe8e1;border-radius:8px;background:#fff}.source-note{display:none;font-size:12px;color:#70807a;background:#fff;border:1px solid #dfe8e1;border-radius:8px;padding:8px 12px;margin-bottom:12px}@media(max-width:900px){.layout{flex-direction:column}.lnb{position:static;width:100%;flex:none;display:flex;flex-wrap:wrap;gap:4px}.lnb-title{width:100%;margin:4px 6px}.lnb-item{width:auto}.lnb-item.sub{padding-left:10px}.lnb-link{width:100%}}.source-bar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;background:#fff;border:1px solid #dfe8e1;border-radius:8px;padding:10px 12px;margin:0 0 14px}.source-label{font-size:12px;color:#70807a;margin-right:2px}.src-btn{height:30px;border:1px solid #c5d6cb;border-radius:15px;background:#fff;color:#3d453e;font-family:inherit;font-size:12px;padding:0 12px;cursor:pointer}.src-btn.active{border-color:#54805f;background:#54805f;color:#fff}.src-btn.small{height:26px;padding:0 10px;font-size:11px}.kind-chips{display:inline-flex;gap:6px;align-items:center;margin-left:6px;padding-left:10px;border-left:1px solid #e3ebe5}.source-note{font-size:12px;color:#70807a}.source-link{margin-left:auto;font-size:12px;color:#54805f;text-decoration:none}.src-badge{background:#f7ede8;color:#c98f80}.nav-tabs{display:flex;gap:8px;margin:0 0 14px}.tab-btn{height:34px;border:1px solid #c5d6cb;border-radius:6px;background:#fff;color:#3d453e;font-family:inherit;font-size:13px;padding:0 14px;cursor:pointer}.tab-btn.active{border-color:#54805f;background:#54805f;color:#fff}.view{display:none}.view.active{display:block}.dashboard-grid{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:14px}.dash-panel.span-2{grid-column:span 2}.dash-panel.span-3{grid-column:span 3}.dash-panel.span-4{grid-column:span 4}.span-6{grid-column:span 6}.overview-grid{margin-bottom:12px}.dash-sub{font-size:12px;color:#70807a;margin-left:auto}.month-chart{min-height:250px}.month-svg{display:block}.mc-bar rect{fill:#7fa88f;cursor:pointer}.mc-bar:hover rect{fill:#54805f}.mc-val{font-size:10px;fill:#3d453e}.mc-x{font-size:11px;fill:#70807a}.mc-line{fill:none;stroke:#d9ab7c;stroke-width:2}.mc-dot{fill:#d9ab7c;stroke:#fff;stroke-width:1.5}.mc-legend{font-size:11px;color:#70807a;margin-top:6px;display:flex;gap:6px;align-items:center}.mc-leg-bar{display:inline-block;width:12px;height:10px;background:#7fa88f;border-radius:2px}.mc-leg-line{display:inline-block;width:14px;height:2px;background:#d9ab7c;margin-left:8px}.donut-wrap{display:flex;flex-direction:column;gap:10px;align-items:center}.donut-wrap svg{flex:0 0 auto;width:168px;height:168px}.donut-legend{width:100%}.donut-seg{cursor:pointer;opacity:.92}.donut-seg:hover,.donut-seg.active{opacity:1;stroke:#3d453e;stroke-width:1.5}.donut-center{font-size:15px;font-weight:700;fill:#3d453e}.donut-center-sub{font-size:11px;fill:#70807a}.donut-legend{list-style:none;margin:0;padding:0;flex:1;min-width:0;display:flex;flex-direction:column;gap:4px}.donut-item{display:grid;grid-template-columns:10px 1fr auto auto;gap:8px;align-items:center;font-size:12px;color:#3d453e;cursor:pointer;padding:2px 4px;border-radius:4px}.donut-item:hover,.donut-item.active{background:#f2f7f3}.donut-swatch{width:10px;height:10px;border-radius:2px;display:inline-block}.donut-label{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.donut-pct{color:#70807a;font-size:11px}.donut-amt{font-weight:600;white-space:nowrap}.purchase-details{margin-top:14px}.purchase-details summary{cursor:pointer;font-size:13px;color:#54805f;padding:10px 14px;background:#fff;border:1px solid #dfe8e1;border-radius:8px;list-style:none}.purchase-details summary::-webkit-details-marker{display:none}.purchase-details summary::before{content:'▸ ';color:#70807a}.purchase-details[open] summary::before{content:'▾ '}.purchase-details .purchase-panel{margin-top:10px}.metric-row{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px;margin-bottom:14px}.metric-sub{font-size:11px;color:#8fa096;margin-top:5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.metric-sub.up{color:#6fa084}.metric-sub.down{color:#c98f80}.dash-filters{display:flex;flex-wrap:wrap;gap:8px;align-items:center;background:#fff;border:1px solid #dfe8e1;border-radius:8px;padding:8px 12px;margin-bottom:12px}.dash-type-chips{display:contents}.dash-custom{display:inline-flex;gap:6px;align-items:center;margin-left:6px;padding-left:10px;border-left:1px solid #e3ebe5}.dash-custom .date-input{height:26px;font-size:11px}.dash-period-label{font-size:12px;color:#70807a;margin-left:4px}.chip{display:inline-flex;align-items:center;gap:6px;height:26px;border:1px solid #54805f;border-radius:13px;background:#eef4f0;color:#54805f;padding:0 6px 0 10px;font-size:12px}.chip-x{border:0;background:transparent;color:#54805f;font-size:15px;line-height:1;cursor:pointer;padding:0 2px}.bar-fill.mine{background:#d9ab7c}.bar-label.mine{color:#c98f80;font-weight:700}.bar-rank{font-size:11px;color:#8fa096;font-weight:400;margin-left:4px}.bar-share{font-size:11px;color:#8fa096;font-weight:400;margin-left:5px}@media(max-width:1200px){.metric-row{grid-template-columns:repeat(3,minmax(0,1fr))}}.metric{background:#fff;border:1px solid #e3ebe5;border-radius:8px;padding:14px 16px}.metric-label{font-size:12px;color:#70807a;margin-bottom:6px}.metric-value{font-size:22px;font-weight:700;color:#3d453e}.dash-panel{background:#fff;border:1px solid #e3ebe5;border-radius:8px;padding:14px 16px;min-width:0}.dash-panel h2{font-size:13px;color:#3d453e;margin:0 0 12px}.dash-head{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:12px}.dash-head h2{margin:0}.dash-select{height:30px;border:1px solid #c2d4c8;border-radius:6px;background:#fff;color:#3d453e;font-family:inherit;font-size:12px;padding:0 8px}.bar-list{display:flex;flex-direction:column;gap:8px}.bar-row{display:grid;grid-template-columns:minmax(88px,160px) 1fr minmax(90px,auto);gap:10px;align-items:center;width:100%;border:0;background:transparent;padding:0;font-family:inherit;text-align:left}.bar-row-button{cursor:pointer}.bar-row-button:hover .bar-label{color:#4f8068;text-decoration:underline}.bar-row-button:focus-visible{outline:2px solid #54805f;outline-offset:2px;border-radius:4px}.bar-label{font-size:12px;color:#3d453e;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.bar-track{height:10px;border-radius:999px;background:#ecf4ee;overflow:hidden}.bar-fill{height:100%;border-radius:999px;background:#7fa88f}.bar-value{font-size:12px;color:#3d453e;text-align:right;font-weight:600;white-space:nowrap}.dashboard-filter-note{display:none;align-items:center;justify-content:space-between;gap:10px;background:#fff;border:1px solid #dfe8e1;border-radius:8px;margin-bottom:14px;padding:10px 12px;color:#3d453e}.dashboard-filter-note strong{color:#54805f}.empty-chart{padding:28px 8px;color:#8fa096;text-align:center}.detail-view .panel{margin-top:0}@media(max-width:900px){.dashboard-grid,.metric-row{grid-template-columns:1fr}.dash-panel.span-2,.dash-panel.span-3,.dash-panel.span-4,.dash-panel.span-6{grid-column:span 1}.donut-wrap{flex-direction:column}.bar-row{grid-template-columns:1fr}.bar-value{text-align:left}.dashboard-filter-note{align-items:flex-start;flex-direction:column}}
""".strip()
    css += """
.purchase-panel{background:#fff;border:1px solid #dfe8e1;border-radius:8px;margin-bottom:14px;padding:14px 16px}.purchase-head{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:10px}.purchase-head h2{font-size:13px;color:#3d453e;margin:0}.purchase-tools{display:flex;flex-wrap:wrap;gap:6px;align-items:center}.purchase-scope{height:28px;border:1px solid #c5d6cb;border-radius:14px;background:#fff;color:#3d453e;font-family:inherit;font-size:12px;padding:0 10px;cursor:pointer}.purchase-scope.active{border-color:#54805f;background:#54805f;color:#fff}.purchase-table-wrap{overflow:auto}.purchase-table{width:100%;min-width:760px;border-collapse:collapse}.purchase-table th{position:static;background:#f2f6f2;color:#3d453e}.purchase-table td,.purchase-table th{padding:8px 9px;border-bottom:1px solid #eaf1ec;font-size:12px}.purchase-type-row{cursor:pointer}.purchase-type-row:hover td{background:#f6f9f7}.purchase-type-row.active td{background:#eef4f0;color:#54805f;font-weight:600}.purchase-note{font-size:12px;color:#70807a;margin:8px 0 0}.purchase-subgrid{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:12px}.purchase-subpanel{border:1px solid #eaf1ec;border-radius:8px;overflow:hidden}.purchase-subpanel h3{font-size:12px;margin:0;padding:9px 10px;background:#f6f9f7;color:#3d453e}.purchase-subpanel .purchase-table{min-width:520px}.purchase-csv{height:28px;border:1px solid #54805f;border-radius:6px;background:#fff;color:#54805f;font-family:inherit;font-size:12px;padding:0 9px;cursor:pointer}@media(max-width:900px){.purchase-head{align-items:flex-start;flex-direction:column}.purchase-subgrid{grid-template-columns:1fr}.purchase-table{min-width:680px}}
""".strip()
    css += """
.subregion-cell{min-width:90px;white-space:nowrap;color:#3d453e}tbody td:nth-child(9){font-weight:600;white-space:nowrap}tbody td:nth-child(10){font-size:12px;color:#70807a;white-space:nowrap}.purchase-clear{height:28px;border:1px solid #54805f;border-radius:14px;background:#fff;color:#54805f;font-family:inherit;font-size:12px;padding:0 10px;cursor:pointer}.purchase-clear.active{background:#54805f;color:#fff}
""".strip()

    js = """
var activeKeyword='all';
var NAV_KEYS=['dashboard:all','dashboard:s2b','dashboard:g2b','details:all','details:s2b','details:g2b:contract','details:g2b:bid','details:g2b:award','g2bcols'];
var activeNav=(function(){try{var v=localStorage.getItem('s2b-nav-v1');return NAV_KEYS.indexOf(v)!==-1?v:'dashboard:all';}catch(e){return 'dashboard:all';}})();
var activeSource=activeNav.split(':')[1]||'all';
var activeG2bKind=activeNav.split(':')[2]||'contract';
var contractSearchText='';
var unsavedOnly=false;
var dateMode='all';
var selectedDateFrom='';
var selectedDateTo='';
var defaultDateFrom='__DEFAULT_DATE_FROM__';
var defaultDateTo='__DEFAULT_DATE_TO__';
var regionStorageKey='s2b-region-overrides-v1';
var deletedStorageKey='s2b-deleted-records-v1';
var schoolTypeStorageKey='s2b-school-type-overrides-v1';
var supabaseUrlKey='s2b-supabase-url-v1';
var supabaseAnonKey='s2b-supabase-anon-key-v1';
var supabaseDefaultUrl='https://fozuzbszeujgskjasvzq.supabase.co';
var supabaseDefaultAnonKey='sb_publishable_bFJbCmjIbzCEracNlI-lhA_9hYn1rdc';
var regionCache=null;
var deletedCache=null;
var schoolTypeCache=null;
var currentPage=1;
var pageSize=(function(){try{var v=parseInt(localStorage.getItem('s2b-page-size-v1'),10);return [20,50,100].indexOf(v)!==-1?v:20;}catch(e){return 20;}})();
var sortKey='date';var sortDir='desc';
var adminMode=(function(){try{return localStorage.getItem('s2b-admin-mode-v1')==='1';}catch(e){return false;}})();
function setPageSize(value){pageSize=parseInt(value,10)||20;try{localStorage.setItem('s2b-page-size-v1',String(pageSize));}catch(e){}currentPage=1;filterCurrent(true);}
function setAdminMode(value){adminMode=!!value;try{localStorage.setItem('s2b-admin-mode-v1',adminMode?'1':'0');}catch(e){}document.body.classList.toggle('admin',adminMode);var btn=document.getElementById('admin-toggle');if(btn){btn.classList.toggle('active',adminMode);btn.textContent=adminMode?'관리 모드 켜짐':'관리 모드';}}
function rowSortValue(row,key){if(key==='amount'){return amountFromRow(row);}if(key==='date'){return row.getAttribute('data-contract-date')||'';}if(key==='name'){return row.getAttribute('data-contract-name')||'';}if(key==='counterpart'){return row.getAttribute('data-counterpart')||'';}if(key==='institution'){var cell=row.querySelector('td:nth-child(7)');return cell?cell.textContent.trim():'';}if(key==='region'){return rowRegionValue(row)+' '+rowSubregionValue(row);}return '';}
function setSort(key){if(sortKey===key){sortDir=sortDir==='asc'?'desc':'asc';}else{sortKey=key;sortDir=(key==='amount'||key==='date')?'desc':'asc';}updateSortUi();filterCurrent();}
function updateSortUi(){document.querySelectorAll('th[data-sort]').forEach(function(th){var key=th.getAttribute('data-sort');var active=key===sortKey;th.classList.toggle('sorted',active);var mark=th.querySelector('.sort-mark');if(mark){mark.textContent=active?(sortDir==='asc'?'▲':'▼'):'';}});}
function applyDatePreset(kind){var today=new Date();var from;var to=today;if(kind==='yesterday'){from=new Date(today.getFullYear(),today.getMonth(),today.getDate()-1);to=from;}else if(kind==='week'){var dow=(today.getDay()+6)%7;from=new Date(today.getFullYear(),today.getMonth(),today.getDate()-dow);}else if(kind==='month'){from=new Date(today.getFullYear(),today.getMonth(),1);}else{return;}var fromEl=document.getElementById('date-from-filter');var toEl=document.getElementById('date-to-filter');if(fromEl){fromEl.value=isoDate(from);}if(toEl){toEl.value=isoDate(to);}applyDateSearch();}
function toggleKeywordMore(btn){var more=document.getElementById('kw-more');if(!more){return;}var open=more.style.display!=='none';more.style.display=open?'none':'contents';btn.textContent=open?btn.getAttribute('data-label-closed'):'접기';}
var dashboardRecords=__DASHBOARD_RECORDS__;
var dashboardRecordMap=null;
var activeDashboardRegion='';
var dashboardDetailFilter=null;
var activePurchaseType='';
var purchaseVendorScope='all';
var lastPurchaseStats=null;
const PURCHASE_TYPES=__PURCHASE_TYPES__;
const PURCHASE_TYPE_OVERRIDES=__PURCHASE_TYPE_OVERRIDES__;
const VENDOR_COURSEWARE_IDS=__VENDOR_COURSEWARE_IDS__;
const VENDOR_CANONICAL=__VENDOR_CANONICAL__;
var REGION_SUPPORT_TOKENS={서울:['서울','서울특별시'],부산:['부산','부산광역시'],대구:['대구','대구광역시'],인천:['인천','인천광역시'],광주:['광주','광주광역시'],대전:['대전','대전광역시'],울산:['울산','울산광역시'],세종:['세종','세종특별자치시'],경기:['경기','경기도'],강원:['강원','강원특별자치도'],충북:['충북','충청북도'],충남:['충남','충청남도'],전북:['전북','전라북도','전북특별자치도'],전남:['전남','전라남도'],경북:['경북','경상북도'],경남:['경남','경상남도'],제주:['제주','제주특별자치도']};
function supportMatchesRegion(region,support){if(!region||!support||support==='\uBBF8\uC9C0\uC815'){return true;}var tokens=REGION_SUPPORT_TOKENS[region]||[region];return tokens.some(function(token){return support.indexOf(token)!==-1;});}
function readJsonStorage(key,fallback){try{return JSON.parse(localStorage.getItem(key)||JSON.stringify(fallback));}catch(e){return fallback;}}
function writeJsonStorage(key,value){localStorage.setItem(key,JSON.stringify(value));}
function getRegionOverrides(){if(regionCache===null){regionCache=readJsonStorage(regionStorageKey,{});}return regionCache;}
function setRegionOverrides(value){regionCache=value||{};writeJsonStorage(regionStorageKey,regionCache);}
function getDeletedRecords(){if(deletedCache===null){deletedCache=readJsonStorage(deletedStorageKey,[]);}return deletedCache;}
function setDeletedRecords(value){deletedCache=value||[];writeJsonStorage(deletedStorageKey,deletedCache);}
function getSchoolTypeOverrides(){if(schoolTypeCache===null){schoolTypeCache=readJsonStorage(schoolTypeStorageKey,{});}return schoolTypeCache;}
function setSchoolTypeOverrides(value){schoolTypeCache=value||{};writeJsonStorage(schoolTypeStorageKey,schoolTypeCache);}
function setStatus(message,type){var el=document.getElementById('sync-status');if(!el){return;}el.textContent=message||'';el.className='sync-status '+(type||'');}
function cleanSupabaseUrl(url){return (url||'').trim().replace(/\\/$/,'');}
function getSupabaseConfig(){return {url:cleanSupabaseUrl(localStorage.getItem(supabaseUrlKey)||supabaseDefaultUrl||''),key:localStorage.getItem(supabaseAnonKey)||supabaseDefaultAnonKey||''};}
function supabaseHeaders(){var cfg=getSupabaseConfig();return {'apikey':cfg.key,'Authorization':'Bearer '+cfg.key,'Content-Type':'application/json'};}
async function supabaseFetch(path,options){var cfg=getSupabaseConfig();if(!cfg.url||!cfg.key){throw new Error('Supabase config is required.');}var response=await fetch(cfg.url+path,Object.assign({headers:supabaseHeaders()},options||{}));if(!response.ok){var text='';try{text=await response.text();}catch(e){}throw new Error('Supabase request failed: '+response.status+(text?' '+text.slice(0,120):''));}return response;}
async function supabaseFetchAll(basePath){var rows=[];var offset=0;while(true){var response=await supabaseFetch(basePath+'&order=record_id&limit=1000&offset='+offset,{method:'GET'});var part=await response.json();rows=rows.concat(part);if(part.length<1000){break;}offset+=1000;if(offset>500000){break;}}return rows;}
async function loadSupabaseRegions(){var rows=await supabaseFetchAll('/rest/v1/region_overrides?select=record_id,region');var map={};rows.forEach(function(row){if(row.record_id&&row.region){map[row.record_id]=row.region;}});return map;}
async function loadSupabaseDeleted(){var rows=await supabaseFetchAll('/rest/v1/deleted_records?select=record_id');return rows.map(function(row){return row.record_id;}).filter(Boolean);}
async function loadSupabaseSchoolTypes(){var rows=await supabaseFetchAll('/rest/v1/school_type_overrides?select=record_id,school_type');var map={};rows.forEach(function(row){if(row.record_id&&row.school_type){map[row.record_id]=row.school_type;}});return map;}
async function upsertSupabaseRegion(id,region){await supabaseFetch('/rest/v1/region_overrides?on_conflict=record_id',{method:'POST',headers:Object.assign(supabaseHeaders(),{'Prefer':'resolution=merge-duplicates,return=minimal'}),body:JSON.stringify({record_id:id,region:region})});}
async function upsertSupabaseDeleted(ids){var rows=ids.map(function(id){return {record_id:id};});await supabaseFetch('/rest/v1/deleted_records?on_conflict=record_id',{method:'POST',headers:Object.assign(supabaseHeaders(),{'Prefer':'resolution=merge-duplicates,return=minimal'}),body:JSON.stringify(rows)});}
function rowHasRegion(row){if(row.getAttribute('data-has-region')==='1'){return true;}var id=row.getAttribute('data-record-id');var regions=getRegionOverrides();var fixed=row.querySelector('.fixed-region');var has=!!(fixed||(id&&regions[id]));if(has){row.setAttribute('data-has-region','1');}return has;}
function rowMatchesDate(row){var date=row.getAttribute('data-contract-date')||'';if(dateMode==='all'){return true;}if(dateMode==='search'){return !!date&&!!selectedDateFrom&&!!selectedDateTo&&date>=selectedDateFrom&&date<=selectedDateTo;}return !!date&&date>=defaultDateFrom&&date<=defaultDateTo;}
function normalizeSearchText(value){return (value||'').toLowerCase().replace(/\\s+/g,'');}
function setContractSearch(value){contractSearchText=normalizeSearchText(value);filterCurrent();}
function clearContractSearch(){contractSearchText='';var el=document.getElementById('contract-search');if(el){el.value='';}filterCurrent();}
function updateSubregion(row,region){if(!row){return;}var cell=row.querySelector('.subregion-cell');if(!cell){return;}var map={};try{map=JSON.parse(cell.getAttribute('data-subregion-by-region')||'{}');}catch(e){map={};}var original=cell.getAttribute('data-original-subregion')||'미지정';var value=(region&&map[region])?map[region]:original;cell.textContent=value;row.setAttribute('data-subregion',value||'미지정');}
function updateRegionalFields(row,region){updateSubregion(row,region);}
function renderSavedRegion(editor,value){var span=document.createElement('span');span.className='region-text saved-region';span.setAttribute('data-region-id',editor.getAttribute('data-region-id')||'');span.textContent=value;editor.replaceWith(span);var row=span.closest('tr');if(row){row.setAttribute('data-has-region','1');updateRegionalFields(row,value);}}
function applyRegions(regions){document.querySelectorAll('.region-editor').forEach(function(editor){var id=editor.getAttribute('data-region-id');var value=id?regions[id]:'';if(value){renderSavedRegion(editor,value);}});}
function applySchoolTypes(types){types=types||{};dashboardRecords.forEach(function(record){if(record.id&&types[record.id]){record.schoolType=types[record.id];}});document.querySelectorAll('#tbody tr').forEach(function(row){var id=row.getAttribute('data-record-id');var value=(id&&types[id])?types[id]:(row.getAttribute('data-school-type')||'');row.setAttribute('data-school-type',value);var cell=row.querySelector('.school-type-cell');if(cell){cell.textContent=value||'일반';}});}
function updateKeywordCounts(){var rows=Array.from(document.querySelectorAll('#tbody tr')).filter(function(row){return row.getAttribute('data-deleted')!=='1'&&rowMatchesSource(row);});document.querySelectorAll('[data-kind="keyword"]').forEach(function(btn){var value=btn.getAttribute('data-filter-value')||'all';var count=value==='all'?rows.length:rows.filter(function(row){var keywords=row.getAttribute('data-keywords')||'';return (','+keywords+',').indexOf(','+value+',')!==-1;}).length;var cnt=btn.querySelector('.cnt');if(cnt){cnt.textContent=count.toLocaleString('ko-KR');}});}
function applyDeleted(deleted){var deletedSet=new Set(deleted||[]);document.querySelectorAll('#tbody tr').forEach(function(row){row.setAttribute('data-deleted',deletedSet.has(row.getAttribute('data-record-id'))?'1':'0');});updateKeywordCounts();filterCurrent();renderDashboard();}
async function loadRemoteState(){try{var localRegions=getRegionOverrides();var localDeleted=getDeletedRecords();var localSchoolTypes=getSchoolTypeOverrides();var regionRemote=await loadSupabaseRegions();var deletedRemote=await loadSupabaseDeleted();var schoolTypeRemote={};try{schoolTypeRemote=await loadSupabaseSchoolTypes();}catch(typeError){schoolTypeRemote={};}var mergedRegions=Object.assign({},regionRemote,localRegions);var mergedDeleted=Array.from(new Set((deletedRemote||[]).concat(localDeleted||[]))).sort();var mergedSchoolTypes=Object.assign({},schoolTypeRemote,localSchoolTypes);setRegionOverrides(mergedRegions);setDeletedRecords(mergedDeleted);setSchoolTypeOverrides(mergedSchoolTypes);applyRegions(mergedRegions);applySchoolTypes(mergedSchoolTypes);applyDeleted(mergedDeleted);setStatus('Supabase data loaded.','ok');}catch(error){applyRegions(getRegionOverrides());applySchoolTypes(getSchoolTypeOverrides());applyDeleted(getDeletedRecords());setStatus('Supabase 연결 실패. 로컬 저장 모드로 동작합니다.','error');}}
async function saveRegion(button){var editor=button.closest('.region-editor');if(!editor){return;}var select=editor.querySelector('.region-select');var value=select?select.value:'';var id=editor.getAttribute('data-region-id');if(!value||!id){setStatus('지역을 선택하세요.','error');return;}button.disabled=true;button.textContent='저장 중';var regions=getRegionOverrides();regions[id]=value;setRegionOverrides(regions);var row=editor.closest('tr');renderSavedRegion(editor,value);if(row){row.setAttribute('data-has-region','1');}if(unsavedOnly){filterCurrent();}setStatus('지역을 로컬에 저장했습니다. Supabase 동기화 중...');try{await upsertSupabaseRegion(id,value);setStatus('지역 저장 완료.','ok');}catch(error){setStatus('지역은 로컬에 저장됨. Supabase 동기화 실패.','error');}}
function selectedIds(){return Array.from(document.querySelectorAll('#tbody tr')).filter(function(row){return row.style.display!=='none'&&row.querySelector('.row-check')&&row.querySelector('.row-check').checked;}).map(function(row){return row.getAttribute('data-record-id');});}
async function deleteSelected(){var ids=selectedIds();if(!ids.length){setStatus('삭제할 항목을 선택하세요.','error');return;}if(!confirm(ids.length+'개 항목을 목록에서 삭제할까요?')){return;}var btn=document.getElementById('delete-selected');btn.disabled=true;var merged=Array.from(new Set(getDeletedRecords().concat(ids))).sort();setDeletedRecords(merged);applyDeleted(merged);setStatus('선택 항목을 로컬에서 삭제했습니다. Supabase 동기화 중...');try{await upsertSupabaseDeleted(ids);setStatus('선택 항목 삭제 완료.','ok');}catch(error){setStatus('삭제는 로컬에 저장됨. Supabase 동기화 실패.','error');}finally{btn.disabled=false;}}
async function syncLocalToSupabase(button){var regions=getRegionOverrides();var deleted=getDeletedRecords();var ids=Object.keys(regions).filter(function(id){return regions[id];});if(!ids.length&&!deleted.length){setStatus('동기화할 로컬 저장값이 없습니다.','ok');return;}if(button){button.disabled=true;}setStatus('로컬 저장값을 Supabase로 동기화 중...');try{for(var i=0;i<ids.length;i++){await upsertSupabaseRegion(ids[i],regions[ids[i]]);}if(deleted.length){await upsertSupabaseDeleted(deleted);}setStatus('로컬 저장값 Supabase 동기화 완료.','ok');}catch(error){setStatus('Supabase 동기화 실패: '+(error.message||'Failed to fetch'),'error');}finally{if(button){button.disabled=false;}}}
function showView(name){if(name==='dashboard'){navigateTo('dashboard:'+activeSource);return;}navigateTo(activeSource==='g2b'?'details:g2b:'+activeG2bKind:'details:'+activeSource);}
function formatWon(value){return (Number(value)||0).toLocaleString('ko-KR')+'\uC6D0';}
function formatWonShort(value){var n=Number(value)||0;var sign=n<0?'-':'';n=Math.abs(n);if(n>=100000000){var eok=n/100000000;return sign+(eok>=100?Math.round(eok).toLocaleString('ko-KR'):eok.toFixed(1))+'억';}if(n>=10000){return sign+Math.round(n/10000).toLocaleString('ko-KR')+'만';}return sign+n.toLocaleString('ko-KR')+'원';}
var DASH_PERIODS={month:'이번 달',m3:'최근 3개월',year:'올해',all:'전체',custom:'직접 입력'};
var dashPeriod=(function(){try{var v=localStorage.getItem('s2b-dash-period-v1');return DASH_PERIODS[v]?v:'all';}catch(e){return 'all';}})();
var dashFrom='';var dashTo='';
var DASH_LEVELS=[{key:'elem',label:'초등',cats:['초등학교']},{key:'mid',label:'중학',cats:['중학교']},{key:'high',label:'고등',cats:['고등학교']},{key:'etc',label:'기타기관',cats:['유치원','기타학교','기타기관']}];
function loadDashSet(storageKey,valid){try{var arr=JSON.parse(localStorage.getItem(storageKey)||'[]');return Array.isArray(arr)?arr.filter(function(k){return valid.indexOf(k)!==-1;}):[];}catch(e){return [];}}
function saveDashSet(storageKey,arr){try{localStorage.setItem(storageKey,JSON.stringify(arr));}catch(e){}}
var dashLevels=loadDashSet('s2b-dash-levels-v1',['elem','mid','high','etc']);
var dashTypes=loadDashSet('s2b-dash-types-v1',['aidt','courseware','teacherAi','tool','hardware','coding','material','book','aiep','service','uncategorized']);
function dashLevelKeyOf(category){for(var i=0;i<DASH_LEVELS.length;i++){if(DASH_LEVELS[i].cats.indexOf(category||'기타기관')!==-1){return DASH_LEVELS[i].key;}}return 'etc';}
var dashCategoryById=null;
function rowIdMatchesLevelType(recordId,typeKey){if(!dashLevels.length&&!dashTypes.length){return true;}if(!dashCategoryById){dashCategoryById={};dashboardRecords.forEach(function(r){dashCategoryById[r.id]=r.schoolCategory;});}if(dashLevels.length&&dashLevels.indexOf(dashLevelKeyOf(dashCategoryById[recordId]))===-1){return false;}if(dashTypes.length&&dashTypes.indexOf(typeKey)===-1){return false;}return true;}
function rowMatchesLevelType(row){if(dashLevels.length&&dashLevels.indexOf(dashLevelKeyOf(row.schoolCategory))===-1){return false;}if(dashTypes.length&&dashTypes.indexOf(classifyPurchaseType(row.name,row.id).key)===-1){return false;}return true;}
function toggleDashSelect(kind,key){var arr=kind==='level'?dashLevels:dashTypes;var idx=arr.indexOf(key);if(idx===-1){arr.push(key);}else{arr.splice(idx,1);}saveDashSet(kind==='level'?'s2b-dash-levels-v1':'s2b-dash-types-v1',arr);renderDashboard();filterCurrent(true);}
function clearDashLevelType(){dashLevels=[];dashTypes=[];saveDashSet('s2b-dash-levels-v1',dashLevels);saveDashSet('s2b-dash-types-v1',dashTypes);renderDashboard();filterCurrent(true);}
function clearDashSelect(kind){if(kind==='level'){dashLevels=[];saveDashSet('s2b-dash-levels-v1',dashLevels);}else{dashTypes=[];saveDashSet('s2b-dash-types-v1',dashTypes);}renderDashboard();filterCurrent(true);}
function renderDashTypeChips(){var box=document.getElementById('dash-type-chips');if(!box||box.getAttribute('data-built')){return;}PURCHASE_TYPES.forEach(function(t){var b=document.createElement('button');b.type='button';b.className='src-btn small';b.setAttribute('data-dtype',t.key);b.textContent=t.label;b.addEventListener('click',function(){toggleDashSelect('type',t.key);});box.appendChild(b);});box.setAttribute('data-built','1');}
function updateDashLevelTypeUi(){renderDashTypeChips();document.querySelectorAll('[data-dlevel]').forEach(function(b){b.classList.toggle('active',dashLevels.indexOf(b.getAttribute('data-dlevel'))!==-1);});document.querySelectorAll('[data-dtype]').forEach(function(b){b.classList.toggle('active',dashTypes.indexOf(b.getAttribute('data-dtype'))!==-1);});var la=document.querySelector('[data-dlevel-all]');if(la){la.classList.toggle('active',!dashLevels.length);}var ta=document.querySelector('[data-dtype-all]');if(ta){ta.classList.toggle('active',!dashTypes.length);}var ln=document.getElementById('dash-level-note');if(ln){ln.textContent=dashLevels.length?'선택: '+DASH_LEVELS.filter(function(l){return dashLevels.indexOf(l.key)!==-1;}).map(function(l){return l.label;}).join(' + '):'여러 개 선택 가능';}var tn=document.getElementById('dash-type-note');if(tn){tn.textContent=dashTypes.length?'선택: '+PURCHASE_TYPES.filter(function(x){return dashTypes.indexOf(x.key)!==-1;}).map(function(x){return x.label;}).join(' + '):'여러 개 선택 가능';}}
var activeMonthPurchaseType=(function(){try{return localStorage.getItem('s2b-month-type-v1')||'';}catch(e){return '';}})();
function populateMonthPurchaseTypeOptions(){var select=document.getElementById('month-purchase-type');if(!select){return;}var html="<option value=''>전체 유형</option>";PURCHASE_TYPES.forEach(function(type){html+='<option value="'+type.key+'">'+escapeHtml(type.label)+'</option>';});select.innerHTML=html;select.value=activeMonthPurchaseType;}
function setMonthPurchaseType(value){activeMonthPurchaseType=value||'';try{localStorage.setItem('s2b-month-type-v1',activeMonthPurchaseType);}catch(e){}renderDashboard(false);}

var VENDOR_ALIAS_RULES=__VENDOR_ALIAS_RULES__;
// 확실한 유통사: 이 업체가 계약대상자이면 계약명의 제품을 만든 제조사 매출로 집계한다 (제품이 없거나 제조사가 둘 이상이거나 '외 N종/건'처럼 여러 상품이 묶인 계약명이면 유통사 그대로).
var DISTRIBUTOR_VENDORS=__DISTRIBUTOR_VENDORS__;
// 코스웨어 유형 계약만 제품 제조사로 귀속하는 유통사 (그 밖의 유형은 해당 업체 매출 그대로)
var TYPED_DISTRIBUTORS=__TYPED_DISTRIBUTORS__;
var PRODUCT_MAKERS=__PRODUCT_MAKERS__;
function distributorMaker(text){if(/외[0-9]+(종|건)/.test(text)){return '';}var makers=[];PRODUCT_MAKERS.forEach(function(rule){var hit=rule.keywords.some(function(k){return text.indexOf(normalizeSearchText(k))!==-1;});if(hit&&makers.indexOf(rule.maker)===-1){makers.push(rule.maker);}});return makers.length===1?makers[0]:'';}
function vendorAlias(name,counterpart,recordId){var text=normalizeSearchText(name||'');var own=normalizeSearchText(counterpart||'');var base=counterpart;var isDistributor=DISTRIBUTOR_VENDORS.some(function(v){return own.indexOf(normalizeSearchText(v))!==-1;})||TYPED_DISTRIBUTORS.some(function(d){return own.indexOf(normalizeSearchText(d.vendor))!==-1&&classifyPurchaseType(name||'',recordId).key===d.type;});if(isDistributor){base=distributorMaker(text)||counterpart;}else{for(var i=0;i<VENDOR_ALIAS_RULES.length&&base===counterpart;i++){var rule=VENDOR_ALIAS_RULES[i];for(var j=0;j<rule.keywords.length;j++){if(text.indexOf(rule.keywords[j])!==-1){var keep=(rule.keepVendors||[]).some(function(v){return own.indexOf(normalizeSearchText(v))!==-1;});if(!keep){base=rule.vendor;}break;}}}}return VENDOR_CANONICAL[base]||base;}
function pad2(n){return (n<10?'0':'')+n;}
function isoDate(d){return d.getFullYear()+'-'+pad2(d.getMonth()+1)+'-'+pad2(d.getDate());}
function computeDashRange(){var today=new Date();var y=today.getFullYear();var m=today.getMonth();if(dashPeriod==='month'){return [isoDate(new Date(y,m,1)),isoDate(today)];}if(dashPeriod==='m3'){return [isoDate(new Date(y,m-2,1)),isoDate(today)];}if(dashPeriod==='year'){return [y+'-01-01',isoDate(today)];}if(dashPeriod==='custom'){return [dashFrom,dashTo];}return ['',''];}
var dashExcludeLarge=(function(){try{return localStorage.getItem('s2b-dash-large-v1')==='1';}catch(e){return false;}})();
var DASH_LARGE_THRESHOLD=1000000000;
function setDashExcludeLarge(value){dashExcludeLarge=!!value;try{localStorage.setItem('s2b-dash-large-v1',dashExcludeLarge?'1':'0');}catch(e){}renderDashboard();}
function recordInDashPeriod(record){if(dashExcludeLarge&&(Number(record.amount)||0)>=DASH_LARGE_THRESHOLD){return false;}var range=computeDashRange();var date=record.contractDate||'';if(range[0]&&(!date||date<range[0])){return false;}if(range[1]&&(!date||date>range[1])){return false;}return true;}
function dashPeriodLabel(){var range=computeDashRange();if(!range[0]&&!range[1]){return '전체 기간';}return (range[0]||'')+' ~ '+(range[1]||'');}
function setDashPeriod(value){if(!DASH_PERIODS[value]){value='all';}if(value==='custom'){var from=document.getElementById('dash-from');var to=document.getElementById('dash-to');dashFrom=from?from.value:'';dashTo=to?to.value:'';if(!dashFrom&&!dashTo){setStatus('기간을 입력하세요.','error');return;}if(dashFrom&&dashTo&&dashFrom>dashTo){var t=dashFrom;dashFrom=dashTo;dashTo=t;}}dashPeriod=value;try{localStorage.setItem('s2b-dash-period-v1',value);}catch(e){}renderDashboard();}
function updateDashFilterUi(){updateDashLevelTypeUi();document.querySelectorAll('[data-period]').forEach(function(btn){btn.classList.toggle('active',(btn.getAttribute('data-period')||'')===dashPeriod);});var large=document.getElementById('dash-large');if(large){large.checked=dashExcludeLarge;}var label=document.getElementById('dash-period-label');if(label){label.textContent=dashPeriodLabel();}var chip=document.getElementById('dash-detail-chip');if(chip){if(dashboardDetailFilter){chip.style.display='inline-flex';chip.innerHTML='<span>세부내역 필터: '+escapeHtml(dashboardFilterLabel(dashboardDetailFilter))+'</span><button type="button" class="chip-x" onclick="clearDashboardFilter();updateDashFilterUi();" aria-label="필터 해제">&times;</button>';}else{chip.style.display='none';chip.innerHTML='';}}}
function formatWonDetail(value){var amount=Number(value)||0;var text=amount.toLocaleString('ko-KR')+'\uC6D0';if(Math.abs(amount)>=100000000){text+=' ('+(amount/100000000).toFixed(1)+'\uC5B5)';}return text;}
var countMaps={};
function addAmount(map,key,amount){key=key||'미지정';map[key]=(map[key]||0)+(Number(amount)||0);if(!countMaps.__current){return;}var cm=countMaps.__current;cm[key]=(cm[key]||0)+1;}
function sortedEntries(map,counts){return Object.keys(map).map(function(key){return {name:key,value:map[key],count:counts?(counts[key]||0):0};}).sort(function(a,b){return b.value-a.value||a.name.localeCompare(b.name,'ko-KR');});}
function escapeHtml(value){return String(value||'').replace(/[&<>"']/g,function(ch){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch];});}
function normalizedIncludes(text,keyword){return normalizeSearchText(text).indexOf(normalizeSearchText(keyword))!==-1;}
function purchaseTypeByKey(key){for(var i=0;i<PURCHASE_TYPES.length;i++){if(PURCHASE_TYPES[i].key===key){return PURCHASE_TYPES[i];}}return PURCHASE_TYPES[PURCHASE_TYPES.length-1];}
function purchaseTypeTooltip(item){var desc={aidt:'AI 디지털 교육자료, AI 디지털 교과서, 발행사 AIDT 계약입니다. 많이 보이는 품목: AIDT, 디지털교육자료, AI디지털교과서.',courseware:'교과 학습형 코스웨어와 진단·평가·문제은행 도구입니다. 많이 보이는 품목: 초코, 홈런, 밀크티, 스마트올, 토도수학, 리딩앤, 플랭, 스쿨플랫, 매쓰플랫, 지니아튜터, 코스웨어. 제품명 없이 에듀테크·프로그램·구독·이용권·라이선스·소프트웨어로만 적힌 계약도 여기에 넣습니다.',teacherAi:'교사의 업무, 콘텐츠 제작, 검색, 상담, AI 활용을 돕는 도구입니다. 많이 보이는 품목: GPT, Claude, Gemini, 유튜브, 캡컷, 커서, Supabase, 진로진학상담.',tool:'수업 진행, 활동, 발표, 협업, 생성형 AI 활용을 돕는 수업도구입니다. 많이 보이는 품목: Canva, Padlet, Kahoot, ZEP, Zoom, Vrew, 메타버스, 클링, 심스페이스.',hardware:'수업이나 학교 운영에 쓰이는 하드웨어와 디바이스입니다. 많이 보이는 품목: 태블릿, 노트북, 전자칠판, 크롬북, 청소기, TV, 냉장고.',coding:'코딩, SW, 개발 학습 관련 도구입니다. 많이 보이는 품목: 코딩, Coding, 퓨너스.',material:'실물 교구와 체험형 자료입니다. 많이 보이는 품목: 레고, 스파이크, 4D프레임, 보드게임, 키트, 드론, 로봇, VR/AR.',book:'교재, 도서, 워크북, 문제집류입니다. 많이 보이는 품목: EBS, 만점왕, 워크북, 문제집, 학습지, 교재 세트.',service:'연수, 컨설팅, 강사, 운영 용역입니다. 많이 보이는 품목: 교원연수, 직무연수, 강사, 컨설팅, 운영용역.',etcDevice:'제품명 없이 물품 구입으로만 적힌 계약입니다(태블릿·노트북 등 하드웨어 유형에 드는 것은 제외). 많이 보이는 표현: 운영 물품 구입, 물품 구매.',uncategorized:'아직 사전 규칙에 걸리지 않은 항목입니다. 목록을 확인해 반복 키워드를 새 유형 규칙에 추가하는 후보입니다.'};var key=item&&item.key?item.key:'uncategorized';return (item&&item.label?item.label:'미분류')+'\\n'+(desc[key]||desc.uncategorized);}
function isComplexContract(name){return /외\\s*\\d+\\s*종/.test(name||'');}
function amountFromRow(row){var cell=row.querySelector('td.tr');var digits=(cell?cell.textContent:'').replace(/[^0-9]/g,'');return Number(digits||0);}
function vendorMatchesScope(row){var vendor=row.getAttribute('data-counterpart')||'';var has=normalizeSearchText(vendor).indexOf(normalizeSearchText('미래엔'))!==-1;if(purchaseVendorScope==='mirae'){return has;}if(purchaseVendorScope==='other'){return !has;}return true;}
function classifyPurchaseType(name,recordId){if(recordId&&PURCHASE_TYPE_OVERRIDES[recordId]){return purchaseTypeByKey(PURCHASE_TYPE_OVERRIDES[recordId]);}if(recordId&&VENDOR_COURSEWARE_IDS[recordId]){return purchaseTypeByKey('courseware');}var text=name||'';var normalized=normalizeSearchText(text);var coursewareGeneric=false;var concreteMatch=false;for(var i=0;i<PURCHASE_TYPES.length;i++){var type=PURCHASE_TYPES[i];if(type.key==='uncategorized'){continue;}for(var j=0;j<type.keywords.length;j++){var keyword=type.keywords[j];if(normalized.indexOf(normalizeSearchText(keyword))!==-1){if(type.key==='courseware'&&(keyword==='코스웨어'||keyword==='AI 코스웨어')){coursewareGeneric=true;}else{concreteMatch=true;}if(type.key!=='courseware'||keyword!=='코스웨어'){return type;}}}}if(coursewareGeneric){return purchaseTypeByKey('courseware');}return purchaseTypeByKey('uncategorized');}
function createPurchaseStats(){var byType={};PURCHASE_TYPES.forEach(function(type){byType[type.key]={key:type.key,label:type.label,count:0,amount:0,complex:0,levels:{},months:{}};});return {byType:byType,totalCount:0,totalAmount:0,complexCount:0};}
function addPurchaseStats(stats,row,type,amount){var item=stats.byType[type.key]||stats.byType.uncategorized;var level=row.getAttribute('data-level')||'기타';var month=(row.getAttribute('data-contract-date')||'').slice(0,7)||'미지정';var complex=isComplexContract(row.getAttribute('data-contract-name')||'');item.count+=1;item.amount+=amount;item.levels[level]=(item.levels[level]||0)+amount;item.months[month]=(item.months[month]||0)+amount;stats.totalCount+=1;stats.totalAmount+=amount;if(complex){item.complex+=1;stats.complexCount+=1;}}
function purchaseStatsItems(stats){return PURCHASE_TYPES.map(function(type){return stats.byType[type.key];}).filter(function(item){return item.count>0||item.key==='uncategorized';}).sort(function(a,b){if(a.key==='total'){return 1;}return b.amount-a.amount||b.count-a.count||a.label.localeCompare(b.label,'ko-KR');});}
function setPurchaseTypeFilter(key){activePurchaseType=activePurchaseType===key?'':key;if(activePurchaseType){showView('details');}else{filterCurrent();}}
function clearPurchaseTypeFilter(){activePurchaseType='';filterCurrent();}
function setPurchaseVendorScope(scope){purchaseVendorScope=scope||'all';filterCurrent();}
function renderPurchaseTypeBars(stats){}
function renderPurchaseStats(stats){lastPurchaseStats=stats;var body=document.getElementById('purchase-type-body');var foot=document.getElementById('purchase-type-foot');var note=document.getElementById('purchase-complex-note');renderPurchaseTypeBars(stats);if(!body||!foot){return;}var rows=purchaseStatsItems(stats);body.innerHTML=rows.map(function(item){var pct=stats.totalAmount?((item.amount/stats.totalAmount)*100).toFixed(1):'0.0';var avg=item.count?Math.round(item.amount/item.count):0;var tooltip=escapeHtml(purchaseTypeTooltip(item));var active=activePurchaseType===item.key?' active':'';return '<tr class="purchase-type-row'+active+'" title="'+tooltip+'" onclick="setPurchaseTypeFilter(\\\''+item.key+'\\\')"><td>'+escapeHtml(item.label)+'</td><td class="tr">'+item.count.toLocaleString('ko-KR')+'</td><td class="tr">'+formatWonDetail(item.amount)+'</td><td class="tr">'+pct+'%</td><td class="tr">'+formatWonDetail(avg)+'</td></tr>';}).join('');var avgTotal=stats.totalCount?Math.round(stats.totalAmount/stats.totalCount):0;foot.innerHTML='<tr><th>합계</th><th class="tr">'+stats.totalCount.toLocaleString('ko-KR')+'</th><th class="tr">'+formatWonDetail(stats.totalAmount)+'</th><th class="tr">100.0%</th><th class="tr">'+formatWonDetail(avgTotal)+'</th></tr>';if(note){note.textContent='복합계약 '+stats.complexCount.toLocaleString('ko-KR')+'건 포함 (단일 제품 기준 아님)';}renderPurchaseCrossTables(stats);updatePurchaseScopeButtons();}
function renderPurchaseCrossTables(stats){var levelEl=document.getElementById('purchase-level-body');var monthEl=document.getElementById('purchase-month-body');if(levelEl){var levels=['초','중','고','기타'];levelEl.innerHTML=purchaseStatsItems(stats).filter(function(item){return item.count>0;}).map(function(item){return '<tr><td>'+escapeHtml(item.label)+'</td>'+levels.map(function(level){return '<td class="tr">'+formatWonDetail(item.levels[level]||0)+'</td>';}).join('')+'</tr>';}).join('');}if(monthEl){var months={};PURCHASE_TYPES.forEach(function(type){var item=stats.byType[type.key];Object.keys(item.months).forEach(function(month){months[month]=true;});});var monthList=Object.keys(months).sort();monthEl.innerHTML=monthList.map(function(month){var cells=purchaseStatsItems(stats).filter(function(item){return item.count>0;}).slice(0,6).map(function(item){return '<td class="tr">'+formatWonDetail(item.months[month]||0)+'</td>';}).join('');return '<tr><td>'+escapeHtml(month)+'</td>'+cells+'</tr>';}).join('');var head=document.getElementById('purchase-month-head');if(head){head.innerHTML='<tr><th>월</th>'+purchaseStatsItems(stats).filter(function(item){return item.count>0;}).slice(0,6).map(function(item){return '<th>'+escapeHtml(item.label)+'</th>';}).join('')+'</tr>';}}}
function updatePurchaseScopeButtons(){document.querySelectorAll('[data-purchase-scope]').forEach(function(btn){btn.classList.toggle('active',(btn.getAttribute('data-purchase-scope')||'all')===purchaseVendorScope);});document.querySelectorAll('[data-purchase-clear]').forEach(function(btn){btn.classList.toggle('active',!activePurchaseType);});}
function downloadPurchaseCsv(){if(!lastPurchaseStats){return;}var lines=['유형,건수,계약금액,비중(%),건당 평균,복합계약'];purchaseStatsItems(lastPurchaseStats).forEach(function(item){var pct=lastPurchaseStats.totalAmount?((item.amount/lastPurchaseStats.totalAmount)*100).toFixed(1):'0.0';var avg=item.count?Math.round(item.amount/item.count):0;lines.push([item.label,item.count,item.amount,pct,avg,item.complex].map(function(value){return '"'+String(value).replace(/"/g,'""')+'"';}).join(','));});var blob=new Blob(['\ufeff'+lines.join('\\n')],{type:'text/csv;charset=utf-8;'});var url=URL.createObjectURL(blob);var a=document.createElement('a');a.href=url;a.download='s2b_purchase_type_summary.csv';document.body.appendChild(a);a.click();a.remove();URL.revokeObjectURL(url);}
function renderBars(id,items,limit,filterType,pinMine){var el=document.getElementById(id);if(!el){return;}var all=items||[];var shown=all.slice(0,limit||12);if(pinMine){var mine=all.filter(function(item){return isMineName(item.name);});mine.forEach(function(item){if(shown.indexOf(item)===-1){item.rank=all.indexOf(item)+1;shown.push(item);}});}if(!shown.length){el.innerHTML='<div class="empty-chart">표시할 매출액이 없습니다.</div>';return;}var total=all.reduce(function(sum,item){return sum+(Number(item.value)||0);},0)||1;var max=Math.max.apply(null,shown.map(function(item){return item.value;}))||1;el.innerHTML=shown.map(function(item){var pct=Math.max(2,Math.round(item.value/max*100));var share=(item.value/total*100);var mineClass=isMineName(item.name)?' mine':'';var label=escapeHtml(item.name)+(item.rank?' <span class="bar-rank">'+item.rank+'위</span>':'');var tip=escapeHtml(item.name+' · '+formatWon(item.value)+' · '+share.toFixed(1)+'%'+(item.count?' · '+item.count.toLocaleString('ko-KR')+'건':''));var click=filterType?' onclick="applyDashboardFilter('+escapeHtml(JSON.stringify(filterType))+','+escapeHtml(JSON.stringify(item.name))+','+escapeHtml(JSON.stringify(item.region||''))+')"':'';return '<button type="button" class="bar-row '+(filterType?'bar-row-button':'')+'" title="'+tip+'"'+click+'><div class="bar-label'+mineClass+'">'+label+'</div><div class="bar-track"><div class="bar-fill'+mineClass+'" style="width:'+pct+'%"></div></div><div class="bar-value">'+formatWonShort(item.value)+'<span class="bar-share">'+share.toFixed(0)+'%</span></div></button>';}).join('');}
function dashboardRows(){var regions=getRegionOverrides();var deleted=new Set(getDeletedRecords()||[]);var schoolTypes=getSchoolTypeOverrides();return dashboardRecords.filter(function(row){return !deleted.has(row.id)&&recordMatchesSource(row)&&recordInDashPeriod(row)&&rowMatchesLevelType(row);}).map(function(row){var hasOverride=Object.prototype.hasOwnProperty.call(regions,row.id);var region=hasOverride?regions[row.id]:(row.region||'\uBBF8\uC9C0\uC815');var original=row.supportOffice||'';var mapped=(region&&row.supportByRegion&&row.supportByRegion[region])?row.supportByRegion[region]:'';var support=(hasOverride&&mapped)?mapped:((original&&original!=='\uBBF8\uC9C0\uC815')?original:(mapped||'\uBBF8\uC9C0\uC815'));if(!supportMatchesRegion(region,support)){support=mapped||'\uBBF8\uC9C0\uC815';}var subregionMapped=(region&&row.subregionByRegion&&row.subregionByRegion[region])?row.subregionByRegion[region]:'';var subregion=(hasOverride&&subregionMapped)?subregionMapped:(row.subregion||subregionMapped||'\uBBF8\uC9C0\uC815');var schoolType=(row.id&&schoolTypes[row.id])?schoolTypes[row.id]:(row.schoolType||'');return Object.assign({},row,{region:region,supportOffice:support,subregion:subregion,schoolType:schoolType,counterpart:vendorAlias(row.name,row.counterpart,row.id)});});}
function dashboardRecordForRow(row){if(dashboardRecordMap===null){dashboardRecordMap={};dashboardRecords.forEach(function(record){dashboardRecordMap[record.id]=record;});}return dashboardRecordMap[row.getAttribute('data-record-id')]||null;}
var CHART_COLORS=['#54805f','#7fa88f','#a8cbb4','#d9ab7c','#ecd2a0','#6fa084','#a9c9b4','#a89478','#c9bc9c','#c98f80','#d9ab9c','#9aa89a','#b8c2b0'];
function monthLabel(name){return name&&name.length>=7?name.slice(2,4)+'.'+name.slice(5,7):name;}
function svgText(tag,attrs,content){return '<'+tag+' '+attrs+'>'+content+'</'+tag+'>';}
function renderMonthChart(items){var el=document.getElementById('month-chart');if(!el){return;}var present=(items||[]).filter(function(item){return item.name&&item.name!=='미지정'&&/^[0-9]{4}-[0-9]{2}$/.test(item.name);});if(!present.length){el.innerHTML='<div class="empty-chart">표시할 매출액이 없습니다.</div>';return;}var byName={};present.forEach(function(item){byName[item.name]=item;});var first=present[0].name;var last=present[present.length-1].name;var data=[];var y=parseInt(first.slice(0,4),10);var m=parseInt(first.slice(5,7),10);while(true){var key=y+'-'+(m<10?'0':'')+m;data.push(byName[key]||{name:key,value:0,count:0});if(key>=last){break;}m+=1;if(m>12){m=1;y+=1;}if(data.length>120){break;}}data=data.slice(-12);var W=Math.max(320,el.clientWidth||600);var H=250;var padL=8;var padR=8;var padT=30;var padB=30;var n=data.length;var maxV=Math.max.apply(null,data.map(function(d){return d.value;}))||1;var maxC=Math.max.apply(null,data.map(function(d){return d.count||0;}))||1;var slot=(W-padL-padR)/n;var bw=Math.max(10,Math.min(46,slot*0.55));var plotH=H-padT-padB;var bars='';var points=[];data.forEach(function(d,i){var h=Math.max(2,d.value/maxV*plotH);var x=padL+i*slot+(slot-bw)/2;var y=H-padB-h;var cx=padL+i*slot+slot/2;var cy=H-padB-((d.count||0)/maxC*plotH*0.85);points.push([cx,cy,d.count||0]);var tip=escapeHtml(d.name+' · '+formatWon(d.value)+' · '+(d.count||0).toLocaleString('ko-KR')+'건');bars+='<g class="mc-bar" data-month="'+escapeHtml(d.name)+'"><title>'+tip+'</title>'+'<rect x="'+x.toFixed(1)+'" y="'+y.toFixed(1)+'" width="'+bw.toFixed(1)+'" height="'+h.toFixed(1)+'" rx="3"></rect>'+'<text class="mc-val" x="'+cx.toFixed(1)+'" y="'+(y-6).toFixed(1)+'" text-anchor="middle">'+escapeHtml(formatWonShort(d.value))+'</text>'+'<text class="mc-x" x="'+cx.toFixed(1)+'" y="'+(H-padB+16)+'" text-anchor="middle">'+escapeHtml(monthLabel(d.name))+'</text></g>';});var line='<polyline class="mc-line" points="'+points.map(function(p){return p[0].toFixed(1)+','+p[1].toFixed(1);}).join(' ')+'"></polyline>'+points.map(function(p){return '<circle class="mc-dot" cx="'+p[0].toFixed(1)+'" cy="'+p[1].toFixed(1)+'" r="3.5"><title>'+p[2].toLocaleString('ko-KR')+'건</title></circle>';}).join('');el.innerHTML='<svg class="month-svg" viewBox="0 0 '+W+' '+H+'" width="100%" height="'+H+'" preserveAspectRatio="none">'+bars+line+'</svg>'+'<div class="mc-legend"><span class="mc-leg-bar"></span>매출액 <span class="mc-leg-line"></span>건수 · 최근 '+n+'개월 · 막대 클릭 시 세부내역</div>';el.querySelectorAll('.mc-bar').forEach(function(g){g.addEventListener('click',function(){applyDashboardFilter('month',g.getAttribute('data-month')||'','');});});}
function donutArc(cx,cy,r,inner,a0,a1){var large=(a1-a0)>Math.PI?1:0;var p=function(rad,a){return (cx+rad*Math.cos(a)).toFixed(2)+' '+(cy+rad*Math.sin(a)).toFixed(2);};return 'M'+p(r,a0)+' A'+r+' '+r+' 0 '+large+' 1 '+p(r,a1)+' L'+p(inner,a1)+' A'+inner+' '+inner+' 0 '+large+' 0 '+p(inner,a0)+' Z';}
function renderDonut(rows,elId,onPick,note,activeKeys){var el=document.getElementById(elId||'purchase-type-chart');if(!el){return;}var data=(rows||[]).filter(function(item){return item.amount>0;});var total=data.reduce(function(sum,item){return sum+item.amount;},0);if(!data.length||!total){el.innerHTML='<div class="empty-chart">표시할 매출액이 없습니다.</div>';return;}var cx=92;var cy=92;var r=84;var inner=54;var angle=-Math.PI/2;var paths='';var legend='';data.forEach(function(item,i){var frac=item.amount/total;var a1=angle+frac*Math.PI*2;var color=CHART_COLORS[i%CHART_COLORS.length];var active=activeKeys?activeKeys.indexOf(item.key)!==-1:activePurchaseType===item.key;var tip=escapeHtml(item.label+' · '+formatWon(item.amount)+' · '+(frac*100).toFixed(1)+'% · '+item.count.toLocaleString('ko-KR')+'건');if(frac>=0.999){paths+='<circle cx="'+cx+'" cy="'+cy+'" r="'+((r+inner)/2)+'" fill="none" stroke="'+color+'" stroke-width="'+(r-inner)+'"><title>'+tip+'</title></circle>';}else{paths+='<path class="donut-seg'+(active?' active':'')+'" d="'+donutArc(cx,cy,r,inner,angle,a1-0.004)+'" fill="'+color+'" data-key="'+escapeHtml(item.key)+'"><title>'+tip+'</title></path>';}angle=a1;legend+='<li class="donut-item'+(active?' active':'')+'" data-key="'+escapeHtml(item.key)+'" title="'+tip+'"><span class="donut-swatch" style="background:'+color+'"></span><span class="donut-label">'+escapeHtml(item.label)+'</span><span class="donut-pct">'+(frac*100).toFixed(0)+'%</span><span class="donut-amt">'+escapeHtml(formatWonShort(item.amount))+'</span></li>';});var center='<text x="'+cx+'" y="'+(cy-4)+'" text-anchor="middle" class="donut-center">'+escapeHtml(formatWonShort(total))+'</text><text x="'+cx+'" y="'+(cy+14)+'" text-anchor="middle" class="donut-center-sub">'+data.reduce(function(s,i){return s+i.count;},0).toLocaleString('ko-KR')+'건</text>';el.innerHTML='<div class="donut-wrap"><svg viewBox="0 0 184 184" width="184" height="184">'+paths+center+'</svg><ul class="donut-legend">'+legend+'</ul></div><div class="purchase-note">'+(note||'세부내역에 걸린 필터 기준 · 조각 클릭 시 해당 유형만 보기')+'</div>';el.querySelectorAll('[data-key]').forEach(function(node){node.addEventListener('click',function(){(onPick||setPurchaseTypeFilter)(node.getAttribute('data-key')||'');});});}
function renderRegionOptions(items){var select=document.getElementById('dashboard-region');if(!select){return;}var current=activeDashboardRegion;var regions=items.map(function(item){return item.name;}).filter(function(name){return name&&name!=='\uBBF8\uC9C0\uC815';});select.innerHTML='<option value="">\uC2DC\uB3C4 \uC120\uD0DD</option>'+regions.map(function(name){return '<option value="'+name+'">'+name+'</option>';}).join('');if(current&&regions.indexOf(current)!==-1){select.value=current;}else{activeDashboardRegion=regions[0]||'';select.value=activeDashboardRegion;}}
function setDashboardRegion(value){activeDashboardRegion=value;renderDashboard(false);}
function schoolTypeLabel(value){return value||'일반학교';}
function renderOverview(){var deleted=new Set(getDeletedRecords()||[]);var typeMap={};var levelMap={};dashboardRecords.forEach(function(row){if(deleted.has(row.id)||!recordMatchesSource(row)||!recordInDashPeriod(row)){return;}var amount=Number(row.amount)||0;var type=classifyPurchaseType(row.name,row.id);var lk=dashLevelKeyOf(row.schoolCategory);var levelOk=!dashLevels.length||dashLevels.indexOf(lk)!==-1;var typeOk=!dashTypes.length||dashTypes.indexOf(type.key)!==-1;if(levelOk){var tm=typeMap[type.key]||(typeMap[type.key]={key:type.key,label:type.label,amount:0,count:0});tm.amount+=amount;tm.count+=1;}if(typeOk){var lm=levelMap[lk]||(levelMap[lk]={key:lk,amount:0,count:0});lm.amount+=amount;lm.count+=1;}});var typeItems=Object.keys(typeMap).map(function(k){return typeMap[k];}).sort(function(a,b){return b.amount-a.amount;});var levelItems=DASH_LEVELS.map(function(l){var m=levelMap[l.key]||{amount:0,count:0};return {key:l.key,label:l.label,amount:m.amount,count:m.count};});var lvLabels=DASH_LEVELS.filter(function(l){return dashLevels.indexOf(l.key)!==-1;}).map(function(l){return l.label;});var tyLabels=PURCHASE_TYPES.filter(function(x){return dashTypes.indexOf(x.key)!==-1;}).map(function(x){return x.label;});var ls=document.getElementById('level-sub');if(ls){ls.textContent=tyLabels.length?(tyLabels.join(' + ')+' 구매 기준'):'전체';}var ts=document.getElementById('type-sub');if(ts){ts.textContent=lvLabels.length?(lvLabels.join(' + ')+' 기준'):'전체';}renderDonut(levelItems,'level-chart',function(k){toggleDashSelect('level',k);},'유형 선택에 따라 바뀜 · 조각을 누르면 학교급 필터에 반영',dashLevels);renderDonut(typeItems,'purchase-type-chart',function(k){toggleDashSelect('type',k);},'학교급 선택에 따라 바뀜 · 조각을 누르면 유형 필터에 반영',dashTypes);}
function renderDashboard(updateRegionSelect){if(updateRegionSelect!==false){updateRegionSelect=true;}updateDashFilterUi();var rows=dashboardRows();var total=rows.reduce(function(sum,row){return sum+(Number(row.amount)||0);},0);var vendorMap={};var monthMap={};var regionMap={};var supportMap={};var schoolMap={};var schoolTypeMap={};var vendorCounts={};var monthCounts={};var regionCounts={};var schoolOrder=['유치원','초등학교','중학교','고등학교','기타학교','기타기관'];var schoolTypeOrder=['선도','연구','중점','일반학교'];rows.forEach(function(row){countMaps.__current=vendorCounts;addAmount(vendorMap,row.counterpart,row.amount);countMaps.__current=regionCounts;addAmount(regionMap,row.region,row.amount);countMaps.__current=null;addAmount(schoolMap,row.schoolCategory||'기타기관',row.amount);addAmount(schoolTypeMap,schoolTypeLabel(row.schoolType),row.amount);});countMaps.__current=null;var monthRows=rows;monthRows.forEach(function(row){countMaps.__current=monthCounts;addAmount(monthMap,(row.contractDate||'').slice(0,7)||'미지정',row.amount);countMaps.__current=null;});var vendorItems=sortedEntries(vendorMap,vendorCounts);var monthItems=sortedEntries(monthMap,monthCounts).sort(function(a,b){return a.name.localeCompare(b.name);});var regionItems=sortedEntries(regionMap,regionCounts);var schoolItems=schoolOrder.map(function(name){return {name:name,value:schoolMap[name]||0};}).filter(function(item){return item.value>0;});var schoolTypeItems=schoolTypeOrder.map(function(name){return {name:name,value:schoolTypeMap[name]||0};}).filter(function(item){return item.value>0;});if(updateRegionSelect){renderRegionOptions(regionItems);}rows.forEach(function(row){if(activeDashboardRegion&&row.region===activeDashboardRegion){addAmount(supportMap,row.subregion||'미지정',row.amount);}});var supportItems=sortedEntries(supportMap).map(function(item){item.region=activeDashboardRegion;return item;});var totalEl=document.getElementById('dash-total');if(totalEl){totalEl.textContent=formatWonShort(total);totalEl.title=formatWon(total);}var countEl=document.getElementById('dash-count');if(countEl){countEl.textContent=rows.length.toLocaleString('ko-KR')+'건';}var avgEl=document.getElementById('dash-avg');if(avgEl){var avg=rows.length?Math.round(total/rows.length):0;avgEl.textContent=formatWonShort(avg);avgEl.title=formatWon(avg);}var allRows=dashboardRecords.filter(function(row){return recordMatchesSourceOnly(row)&&!(new Set(getDeletedRecords()||[])).has(row.id);});var now=new Date();var thisKey=now.getFullYear()+'-'+pad2(now.getMonth()+1);var prevDate=new Date(now.getFullYear(),now.getMonth()-1,1);var prevKey=prevDate.getFullYear()+'-'+pad2(prevDate.getMonth()+1);var thisSum=0;var prevSum=0;allRows.forEach(function(row){var key=(row.contractDate||'').slice(0,7);if(key===thisKey){thisSum+=Number(row.amount)||0;}else if(key===prevKey){prevSum+=Number(row.amount)||0;}});var momEl=document.getElementById('dash-mom');var momSub=document.getElementById('dash-mom-sub');if(momEl){momEl.textContent=formatWonShort(thisSum);momEl.title=formatWon(thisSum);}if(momSub){var diff=prevSum?((thisSum-prevSum)/prevSum*100):null;momSub.textContent=(now.getMonth()+1)+'월 · 전월 '+formatWonShort(prevSum)+(diff===null?'':' · '+(diff>=0?'+':'')+diff.toFixed(0)+'%');momSub.className='metric-sub '+(diff===null?'':(diff>=0?'up':'down'));}var mineSum=0;rows.forEach(function(row){if(isMineName(row.counterpart)){mineSum+=Number(row.amount)||0;}});var mineEl=document.getElementById('dash-mine');var mineSub=document.getElementById('dash-mine-sub');if(mineEl){mineEl.textContent=(total?(mineSum/total*100).toFixed(1):'0.0')+'%';mineEl.title='미래엔 '+formatWon(mineSum)+' / 전체 '+formatWon(total);}if(mineSub){var mineRank=0;vendorItems.forEach(function(item,index){if(!mineRank&&isMineName(item.name)){mineRank=index+1;}});mineSub.textContent='미래엔 '+formatWonShort(mineSum)+(mineRank?' · '+mineRank+'위':'')+(vendorItems.length?' · 1위 '+vendorItems[0].name:'');}var periodEl=document.getElementById('dash-total-sub');if(periodEl){periodEl.textContent=dashPeriodLabel()+(activeSource==='s2b'?'':' · 계약 건만 집계');}var monthTitle=document.getElementById('month-title');if(monthTitle){var picked=DASH_LEVELS.filter(function(l){return dashLevels.indexOf(l.key)!==-1;}).map(function(l){return l.label;}).concat(PURCHASE_TYPES.filter(function(x){return dashTypes.indexOf(x.key)!==-1;}).map(function(x){return x.label;}));monthTitle.textContent=(picked.length?picked.join(' · ')+' ':'전체 ')+'월별 매출 추이';}var supportTitle=document.getElementById('support-title');if(supportTitle){supportTitle.textContent=(activeDashboardRegion||'\uC2DC\uB3C4')+' 세부지역별 매출액';}renderBars('vendor-chart',vendorItems,12,'vendor',true);renderMonthChart(monthItems);renderBars('region-chart',regionItems,17,'region');renderBars('support-chart',supportItems,14,'subregion');renderOverview();renderBars('school-type-chart',schoolTypeItems,4,'schoolType');}
function rowRegionValue(row){var id=row.getAttribute('data-record-id');var regions=getRegionOverrides();if(id&&regions[id]){return regions[id];}var record=dashboardRecordForRow(row);if(record&&record.region){return record.region;}var fixed=row.querySelector('.fixed-region');if(fixed&&fixed.textContent.trim()){return fixed.textContent.trim();}var select=row.querySelector('.region-select');return select&&select.value?select.value:'\uBBF8\uC9C0\uC815';}
function rowSubregionValue(row){var region=rowRegionValue(row);var record=dashboardRecordForRow(row);if(record){var mapped=(region&&record.subregionByRegion&&record.subregionByRegion[region])?record.subregionByRegion[region]:'';if(mapped){return mapped;}if(record.subregion){return record.subregion;}}var cell=row.querySelector('.subregion-cell');var value=cell?(cell.textContent||'').trim():(row.getAttribute('data-subregion')||'');return value||'\uBBF8\uC9C0\uC815';}
function rowMatchesDashboardFilter(row){if(!dashboardDetailFilter){return true;}var value=dashboardDetailFilter.value||'';if(dashboardDetailFilter.type==='vendor'){return vendorAlias(row.getAttribute('data-contract-name')||'',row.getAttribute('data-counterpart')||'\uBBF8\uC9C0\uC815',row.getAttribute('data-record-id')||'')===value;}if(dashboardDetailFilter.type==='month'){return ((row.getAttribute('data-contract-date')||'').slice(0,7)||'\uBBF8\uC9C0\uC815')===value;}if(dashboardDetailFilter.type==='school'){return (row.getAttribute('data-school-category')||'\uAE30\uD0C0\uAE30\uAD00')===value;}if(dashboardDetailFilter.type==='schoolType'){return schoolTypeLabel(row.getAttribute('data-school-type')||'')===value;}if(dashboardDetailFilter.type==='region'){return rowRegionValue(row)===value;}if(dashboardDetailFilter.type==='subregion'){return rowSubregionValue(row)===value&&(!dashboardDetailFilter.region||rowRegionValue(row)===dashboardDetailFilter.region);}return true;}
function dashboardFilterLabel(filter){if(!filter){return '';}var names={vendor:'업체',month:'월',school:'학교급',schoolType:'학교구분',region:'시도',subregion:'세부지역'};var prefix=names[filter.type]||'대시보드';return prefix+': '+filter.value+(filter.type==='subregion'&&filter.region?' ('+filter.region+')':'');}
function updateDashboardFilterNote(){var note=document.getElementById('dashboard-filter-note');var text=document.getElementById('dashboard-filter-text');if(!note||!text){return;}if(dashboardDetailFilter){text.textContent=dashboardFilterLabel(dashboardDetailFilter);note.style.display='flex';}else{note.style.display='none';text.textContent='';}}
function activateAllKeywordButton(){document.querySelectorAll('[data-kind="keyword"]').forEach(function(item){item.classList.toggle('active',(item.getAttribute('data-filter-value')||'')==='all');});}
function applyDashboardFilter(type,value,region){dashboardDetailFilter={type:type,value:value,region:region||''};activeKeyword='all';contractSearchText='';unsavedOnly=false;dateMode='all';selectedDateFrom='';selectedDateTo='';var search=document.getElementById('contract-search');if(search){search.value='';}clearDateInputs();syncDateToggles();activateAllKeywordButton();showView('details');filterCurrent();setStatus('대시보드 필터가 적용되었습니다.','ok');}
function clearDashboardFilter(){dashboardDetailFilter=null;updateDashboardFilterNote();filterCurrent();}
function toggleAll(master){document.querySelectorAll('#tbody tr').forEach(function(row){if(row.style.display!=='none'){var cb=row.querySelector('.row-check');if(cb){cb.checked=master.checked;}}});}
function updateUnsavedUi(){var btn=document.getElementById('unsaved-only-btn');if(btn){btn.classList.toggle('active',unsavedOnly);btn.setAttribute('aria-pressed',unsavedOnly?'true':'false');btn.textContent=unsavedOnly?'\uC9C0\uC5ED \uBBF8\uC800\uC7A5\uB9CC \uD45C\uC2DC \uC911':'\uC9C0\uC5ED \uBBF8\uC800\uC7A5\uB9CC \uBCF4\uAE30';}var state=document.getElementById('filter-state');if(state){state.classList.toggle('active',unsavedOnly);state.textContent=unsavedOnly?'\uC9C0\uC5ED \uBBF8\uC800\uC7A5 \uD544\uD130 \uC801\uC6A9 \uC911':'\uC9C0\uC5ED \uD544\uD130 \uAEBC\uC9D0';}}
function renderPagination(total){var els=document.querySelectorAll('.pagination');if(!els.length){return;}var pages=Math.max(1,Math.ceil(total/pageSize));if(currentPage>pages){currentPage=pages;}if(currentPage<1){currentPage=1;}if(total<=pageSize){els.forEach(function(el){el.innerHTML='';el.style.display='none';});return;}var html='<button type="button" class="page-btn" onclick="setPage(1)" '+(currentPage===1?'disabled':'')+'>&laquo;</button>';html+='<button type="button" class="page-btn" onclick="setPage('+(currentPage-1)+')" '+(currentPage===1?'disabled':'')+'>&lsaquo;</button>';var start=Math.max(1,currentPage-3);var end=Math.min(pages,start+6);start=Math.max(1,end-6);for(var i=start;i<=end;i++){html+='<button type="button" class="page-btn '+(i===currentPage?'active':'')+'" onclick="setPage('+i+')">'+i+'</button>';}html+='<button type="button" class="page-btn" onclick="setPage('+(currentPage+1)+')" '+(currentPage===pages?'disabled':'')+'>&rsaquo;</button>';html+='<button type="button" class="page-btn" onclick="setPage('+pages+')" '+(currentPage===pages?'disabled':'')+'>&raquo;</button>';html+='<span class="page-info">'+currentPage+' / '+pages+'</span>';els.forEach(function(el){el.style.display='flex';el.innerHTML=html;});}
function setPage(page){currentPage=page;filterCurrent(true);var wrap=document.querySelector('.table-wrap');if(wrap&&wrap.scrollIntoView){wrap.scrollIntoView({block:'start'});}}
function resetPage(){currentPage=1;}
function filterCurrent(keepPage){if(!keepPage){resetPage();}updateUnsavedUi();updateDashboardFilterNote();var rows=document.querySelectorAll('#tbody tr');var matches=[];var purchaseStats=createPurchaseStats();rows.forEach(function(row){var keywords=row.getAttribute('data-keywords')||'';var keywordMatch=activeKeyword==='all'||(','+keywords+',').indexOf(','+activeKeyword+',')!==-1;var contractText=normalizeSearchText(row.getAttribute('data-search-text')||row.getAttribute('data-contract-name')||'');var contractMatch=!contractSearchText||contractText.indexOf(contractSearchText)!==-1;var deleted=row.getAttribute('data-deleted')==='1';var unsavedMatch=!unsavedOnly||!rowHasRegion(row);var dashboardMatch=rowMatchesDashboardFilter(row);var type=classifyPurchaseType(row.getAttribute('data-contract-name')||'',row.getAttribute('data-record-id')||'');row.setAttribute('data-purchase-type',type.key);var purchaseMatch=!activePurchaseType||type.key===activePurchaseType;var vendorScopeMatch=vendorMatchesScope(row);var matched=keywordMatch&&contractMatch&&!deleted&&unsavedMatch&&rowMatchesDate(row)&&dashboardMatch&&purchaseMatch&&vendorScopeMatch&&rowMatchesSource(row);row.setAttribute('data-filter-match',matched?'1':'0');if(matched){matches.push(row);if(rowIdMatchesLevelType(row.getAttribute('data-record-id')||'',type.key)){addPurchaseStats(purchaseStats,row,type,amountFromRow(row));}}});renderPurchaseStats(purchaseStats);if(sortKey){var dir=sortDir==='asc'?1:-1;matches.sort(function(a,b){var va=rowSortValue(a,sortKey);var vb=rowSortValue(b,sortKey);if(typeof va==='number'&&typeof vb==='number'){return (va-vb)*dir;}return String(va).localeCompare(String(vb),'ko-KR')*dir;});}var sumAmount=matches.reduce(function(sum,row){return sum+amountFromRow(row);},0);var amountEl=document.getElementById('visible-amount');if(amountEl){amountEl.textContent=formatWonShort(sumAmount);amountEl.title=formatWon(sumAmount);}var total=matches.length;var pages=Math.max(1,Math.ceil(total/pageSize));if(currentPage>pages){currentPage=pages;}var start=(currentPage-1)*pageSize;var end=start+pageSize;rows.forEach(function(row){row.style.display='none';var cb=row.querySelector('.row-check');if(cb){cb.checked=false;}var no=row.querySelector('.row-no');if(no){no.textContent='';}});var tbodyEl=document.getElementById('tbody');matches.slice(start,end).forEach(function(row,index){if(tbodyEl){tbodyEl.appendChild(row);}row.style.display='';var no=row.querySelector('.row-no');if(no){no.textContent=start+index+1;}});document.getElementById('visible-count').textContent=total.toLocaleString('ko-KR');document.getElementById('no-result').style.display=total===0?'block':'none';renderPagination(total);var master=document.querySelector('thead input[type="checkbox"]');if(master){master.checked=false;}}
function rowMatchesSource(row){var src=row.getAttribute('data-source')||'s2b';if(activeSource!=='all'&&src!==activeSource){return false;}if(src==='g2b'&&(row.getAttribute('data-g2b-kind')||'contract')!==activeG2bKind){return false;}return true;}
function recordMatchesSource(record){var src=record.source||'s2b';if(activeSource!=='all'&&src!==activeSource){return false;}return src!=='g2b'||(record.kind||'contract')==='contract';}
function recordMatchesSourceOnly(record){return recordMatchesSource(record);}
function isMineName(name){return normalizeSearchText(name||'').indexOf(normalizeSearchText('미래엔'))!==-1;}
function applyNavState(){var parts=activeNav.split(':');var view=parts[0];if(view!=='g2bcols'){activeSource=parts[1]||'all';activeG2bKind=parts[2]||'contract';}else{var frame=document.getElementById('g2b-frame');var kind=(activeSource==='g2b'&&activeG2bKind)?activeG2bKind:'contract';var src='g2b.html?embed=1&source='+kind;if(frame&&frame.getAttribute('data-src')!==src){frame.setAttribute('data-src',src);frame.src=src;}}document.querySelectorAll('.view').forEach(function(el){el.classList.toggle('active',el.getAttribute('data-view')===view);});document.querySelectorAll('[data-nav]').forEach(function(btn){var key=btn.getAttribute('data-nav')||'';var active=key===activeNav||(key==='details:g2b'&&(activeNav.indexOf('details:g2b:')===0||activeNav==='g2bcols'));btn.classList.toggle('active',active);});var note=document.getElementById('source-note');if(note){note.textContent='';note.style.display='none';}}
function navigateTo(key){if(NAV_KEYS.indexOf(key)===-1){key='dashboard:all';}activeNav=key;try{localStorage.setItem('s2b-nav-v1',key);}catch(e){}applyNavState();if(key==='g2bcols'){window.scrollTo({top:0});return;}updateKeywordCounts();if(key.indexOf('dashboard')===0){renderDashboard();}else{filterCurrent();}window.scrollTo({top:0});}
function updateSourceUi(){applyNavState();}
function filterTable(btn,kind,value){activeKeyword=value;document.querySelectorAll('[data-kind="keyword"]').forEach(function(item){item.classList.remove('active');});btn.classList.add('active');filterCurrent();}
function toggleUnsavedOnly(){unsavedOnly=!unsavedOnly;filterCurrent();}
function syncDateToggles(){var all=document.getElementById('all-view');if(all){all.checked=dateMode==='all';}}
function clearDateInputs(){var from=document.getElementById('date-from-filter');var to=document.getElementById('date-to-filter');if(from){from.value='';}if(to){to.value='';}}
function setAllView(checked){dateMode='all';selectedDateFrom='';selectedDateTo='';clearDateInputs();syncDateToggles();filterCurrent();}
function applyDateSearch(){var from=document.getElementById('date-from-filter');var to=document.getElementById('date-to-filter');selectedDateFrom=from?from.value:'';selectedDateTo=to?to.value:'';if(!selectedDateFrom&&!selectedDateTo){setStatus('Select a date range.','error');return;}if(!selectedDateFrom){selectedDateFrom=selectedDateTo;}if(!selectedDateTo){selectedDateTo=selectedDateFrom;}if(selectedDateFrom>selectedDateTo){var tmp=selectedDateFrom;selectedDateFrom=selectedDateTo;selectedDateTo=tmp;}if(from){from.value=selectedDateFrom;}if(to){to.value=selectedDateTo;}dateMode='search';syncDateToggles();filterCurrent();setStatus('Showing selected date range.','ok');}
function clearDateSearch(){dateMode='all';selectedDateFrom='';selectedDateTo='';clearDateInputs();syncDateToggles();filterCurrent();}
document.addEventListener('DOMContentLoaded',function(){populateMonthPurchaseTypeOptions();setAdminMode(adminMode);updateSortUi();var ps=document.getElementById('page-size');if(ps){ps.value=String(pageSize);}updateSourceUi();syncDateToggles();applyRegions(getRegionOverrides());applySchoolTypes(getSchoolTypeOverrides());applyDeleted(getDeletedRecords());loadRemoteState();});
""".strip()
    js = js.replace("__DEFAULT_DATE_FROM__", default_date_from).replace("__DEFAULT_DATE_TO__", default_date_to)
    js = js.replace("__DASHBOARD_RECORDS__", dashboard_json.replace("</", "<\\/"))
    js = js.replace("__VENDOR_COURSEWARE_IDS__", vendor_courseware_json)
    js = js.replace("__PURCHASE_TYPES__", purchase_types_json).replace("__PURCHASE_TYPE_OVERRIDES__", purchase_type_overrides_json)
    for placeholder, value in (("__VENDOR_ALIAS_RULES__", VENDOR_ALIAS_RULES), ("__DISTRIBUTOR_VENDORS__", DISTRIBUTOR_VENDORS),
                               ("__TYPED_DISTRIBUTORS__", TYPED_DISTRIBUTORS), ("__PRODUCT_MAKERS__", PRODUCT_MAKERS)):
        js = js.replace(placeholder, json.dumps(value, ensure_ascii=False, separators=(",", ":")))
    js = js.replace("__VENDOR_CANONICAL__", vendor_canonical_json)

    return (
        "<!DOCTYPE html><html lang='ko'><head>"
        "<meta charset='UTF-8'><meta name='viewport' content='width=device-width,initial-scale=1.0'>"
        "<title>S2B 수의계약 누적 내역</title>"
        "<style>" + css + "</style></head><body>"
        "<div class='wrap'>"
        "<div class='header'><h1>학교장터 · 나라장터 교육기관 계약 누적 내역</h1>"
        "<div class='meta'>&#45572;&#51201; &#49373;&#49457;: " + esc(exported_at) + " &middot; <a href='g2b.html' style='color:#fff'>나라장터 교육기관 입찰·계약 보기 &rarr;</a></div></div>"
        "<div class='layout'><nav class='lnb' aria-label='메뉴'>"
        "<div class='lnb-title'>대시보드</div>"
        "<button type='button' class='lnb-item' data-nav='dashboard:all' onclick=\"navigateTo('dashboard:all')\"><span>통합</span><span class='cnt'>" + "{:,}".format(source_counts['s2b'] + g2b_kind_counts['contract']) + "</span></button>"
        "<button type='button' class='lnb-item' data-nav='dashboard:s2b' onclick=\"navigateTo('dashboard:s2b')\"><span>S2B 학교장터</span><span class='cnt'>" + "{:,}".format(source_counts['s2b']) + "</span></button>"
        "<button type='button' class='lnb-item' data-nav='dashboard:g2b' onclick=\"navigateTo('dashboard:g2b')\"><span>G2B 나라장터</span><span class='cnt'>" + "{:,}".format(g2b_kind_counts['contract']) + "</span></button>"
        "<div class='lnb-title'>세부내역</div>"
        "<button type='button' class='lnb-item' data-nav='details:all' onclick=\"navigateTo('details:all')\"><span>통합 세부내역</span><span class='cnt'>" + "{:,}".format(source_counts['s2b'] + source_counts['g2b']) + "</span></button>"
        "<button type='button' class='lnb-item' data-nav='details:s2b' onclick=\"navigateTo('details:s2b')\"><span>S2B 세부내역</span><span class='cnt'>" + "{:,}".format(source_counts['s2b']) + "</span></button>"
        "<button type='button' class='lnb-item' data-nav='details:g2b' onclick=\"navigateTo('details:g2b:contract')\"><span>G2B 세부내역</span><span class='cnt'>" + "{:,}".format(source_counts['g2b']) + "</span></button>"
        "<button type='button' class='lnb-item sub' data-nav='details:g2b:bid' onclick=\"navigateTo('details:g2b:bid')\"><span>입찰공고</span><span class='cnt'>" + "{:,}".format(g2b_kind_counts['bid']) + "</span></button>"
        "<button type='button' class='lnb-item sub' data-nav='details:g2b:contract' onclick=\"navigateTo('details:g2b:contract')\"><span>계약</span><span class='cnt'>" + "{:,}".format(g2b_kind_counts['contract']) + "</span></button>"
        "<button type='button' class='lnb-item sub' data-nav='details:g2b:award' onclick=\"navigateTo('details:g2b:award')\"><span>낙찰</span><span class='cnt'>" + "{:,}".format(g2b_kind_counts['award']) + "</span></button>"
        "<button type='button' class='lnb-item sub' data-nav='g2bcols' onclick=\"navigateTo('g2bcols')\"><span>전용 컬럼 보기</span><span class='cnt'>&rarr;</span></button>"
        "</nav><div class='content'>"
        "<section class='view active' data-view='dashboard'>"
        "<div class='dash-filters'><span class='source-label'>기간</span>"
        "<button type='button' class='src-btn small' data-period='month' onclick=\"setDashPeriod('month')\">이번 달</button>"
        "<button type='button' class='src-btn small' data-period='m3' onclick=\"setDashPeriod('m3')\">최근 3개월</button>"
        "<button type='button' class='src-btn small' data-period='year' onclick=\"setDashPeriod('year')\">올해</button>"
        "<button type='button' class='src-btn small' data-period='all' onclick=\"setDashPeriod('all')\">전체</button>"
        "<span class='dash-custom'><input type='date' id='dash-from' class='date-input'> ~ <input type='date' id='dash-to' class='date-input'><button type='button' class='src-btn small' data-period='custom' onclick=\"setDashPeriod('custom')\">적용</button></span>"
        "<span class='dash-period-label' id='dash-period-label'></span><label class='date-toggle' title='나라장터의 대형 시스템 구축 계약 등 10억 원 이상 건을 집계에서 뺍니다'><input type='checkbox' id='dash-large' onchange='setDashExcludeLarge(this.checked)'> 10억 이상 제외</label><span class='chip' id='dash-detail-chip' style='display:none'></span></div>"
        "<div class='dash-filters' id='dash-level-filters'><span class='source-label'>학교급</span>"
        "<button type='button' class='src-btn small' data-dlevel-all='1' onclick=\"clearDashSelect('level')\">전체</button>"
        "<button type='button' class='src-btn small' data-dlevel='elem' onclick=\"toggleDashSelect('level','elem')\">초등</button>"
        "<button type='button' class='src-btn small' data-dlevel='mid' onclick=\"toggleDashSelect('level','mid')\">중학</button>"
        "<button type='button' class='src-btn small' data-dlevel='high' onclick=\"toggleDashSelect('level','high')\">고등</button>"
        "<button type='button' class='src-btn small' data-dlevel='etc' title='유치원·기타학교·교육청 등 초/중/고가 아닌 기관' onclick=\"toggleDashSelect('level','etc')\">기타기관</button>"
        "<span class='dash-period-label' id='dash-level-note'>여러 개 선택 가능</span></div>"
        "<div class='dash-filters' id='dash-type-filters'><span class='source-label'>유형</span>"
        "<button type='button' class='src-btn small' data-dtype-all='1' onclick=\"clearDashSelect('type')\">전체</button>"
        "<span id='dash-type-chips' class='dash-type-chips'></span>"
        "<span class='dash-period-label' id='dash-type-note'>여러 개 선택 가능</span></div>"
        "<div class='dashboard-grid overview-grid'><div class='dash-panel span-3'><div class='dash-head'><h2>학교급별 계약금액</h2><span class='dash-sub' id='level-sub'>전체</span></div><div id='level-chart'></div></div><div class='dash-panel span-3'><div class='dash-head'><h2>구매 유형별 계약금액</h2><span class='dash-sub' id='type-sub'>전체</span></div><div id='purchase-type-chart'></div></div></div>"
        "<div class='metric-row'>"
        "<div class='metric'><div class='metric-label'>총매출액</div><div class='metric-value' id='dash-total'>0원</div><div class='metric-sub' id='dash-total-sub'></div><div class='metric-sub' id='source-note' style='display:none'></div></div>"
        "<div class='metric'><div class='metric-label'>계약 건수</div><div class='metric-value' id='dash-count'>0건</div></div>"
        "<div class='metric'><div class='metric-label'>건당 평균</div><div class='metric-value' id='dash-avg'>0원</div></div>"
        "<div class='metric'><div class='metric-label'>이번 달 매출</div><div class='metric-value' id='dash-mom'>0원</div><div class='metric-sub' id='dash-mom-sub'></div></div>"
        "<div class='metric'><div class='metric-label'>미래엔 점유율</div><div class='metric-value' id='dash-mine'>0%</div><div class='metric-sub' id='dash-mine-sub'></div></div>"
        "</div>"
        "<div class='dashboard-grid'><div class='dash-panel span-6'><div class='dash-head'><h2 id='month-title'>월별 매출 추이</h2></div><div id='month-chart' class='month-chart'></div></div><div class='dash-panel span-3'><h2>업체별 매출액</h2><div class='bar-list' id='vendor-chart'></div></div><div class='dash-panel span-3'><h2>시도별 매출액</h2><div class='bar-list' id='region-chart'></div></div><div class='dash-panel span-3'><div class='dash-head'><h2 id='support-title'>시도 세부지역별 매출액</h2><select id='dashboard-region' class='dash-select' onchange='setDashboardRegion(this.value)'></select></div><div class='bar-list' id='support-chart'></div></div><div class='dash-panel span-3'><h2>학교구분별 매출액</h2><div class='bar-list' id='school-type-chart'></div></div></div><details class='purchase-details'><summary>구매 유형 상세 표 · 유형 × 학교급 · 유형 × 월별 추이 · CSV</summary><div class='purchase-panel'><div class='purchase-head'><h2>구매 유형별 계약금액</h2><div class='purchase-tools'><button type='button' class='purchase-clear' data-purchase-clear='1' onclick='clearPurchaseTypeFilter()'>전체로 보기</button><button type='button' class='purchase-scope active' data-purchase-scope='all' onclick=\"setPurchaseVendorScope('all')\">전체</button><button type='button' class='purchase-scope' data-purchase-scope='mirae' onclick=\"setPurchaseVendorScope('mirae')\">미래엔</button><button type='button' class='purchase-scope' data-purchase-scope='other' onclick=\"setPurchaseVendorScope('other')\">그 외</button><button type='button' class='purchase-csv' onclick='downloadPurchaseCsv()'>CSV 다운로드</button></div></div><div class='purchase-table-wrap'><table class='purchase-table'><thead><tr><th>유형</th><th class='tr'>건수</th><th class='tr'>계약금액 합</th><th class='tr'>비중</th><th class='tr'>건당 평균</th></tr></thead><tbody id='purchase-type-body'></tbody><tfoot id='purchase-type-foot'></tfoot></table></div><div id='purchase-complex-note' class='purchase-note'>복합계약 0건 포함 (단일 제품 기준 아님)</div><div class='purchase-subgrid'><div class='purchase-subpanel'><h3>유형 × 학교급</h3><div class='purchase-table-wrap'><table class='purchase-table'><thead><tr><th>유형</th><th class='tr'>초</th><th class='tr'>중</th><th class='tr'>고</th><th class='tr'>기타</th></tr></thead><tbody id='purchase-level-body'></tbody></table></div></div><div class='purchase-subpanel'><h3>유형 × 월별 추이</h3><div class='purchase-table-wrap'><table class='purchase-table'><thead id='purchase-month-head'></thead><tbody id='purchase-month-body'></tbody></table></div></div></div></div></details></section>"
        "<section class='view detail-view' data-view='details'><div id='dashboard-filter-note' class='dashboard-filter-note'><span>대시보드 필터 적용 중: <strong id='dashboard-filter-text'></strong></span><button type='button' class='action-btn secondary' onclick='clearDashboardFilter()'>필터 해제</button></div><div class='panel'><h2>&#44160;&#49353;&#50612;&#47196; &#54596;&#53552;&#47553;</h2><div class='filters'>" + keyword_buttons + "</div></div>"
        "<div class='summary'><span>총 <strong id='visible-count'>" + str(default_visible_count) + "</strong>건 · 합계 <strong id='visible-amount' class='amount-strong'>0원</strong></span>"
        "<label class='page-size'>페이지당 <select id='page-size' class='dash-select' onchange='setPageSize(this.value)'><option value='20'>20</option><option value='50'>50</option><option value='100'>100</option></select>건</label>"
        "<a href='" + esc(ref_url) + "' target='_blank' rel='noopener' class='s2b-link'>S2B &#49688;&#51032;&#44228;&#50557; &#45236;&#50669; &#48148;&#47196;&#44032;&#44592; &#8599;</a></div>"
        "<div class='toolbar date-tools'><label class='date-toggle'><input type='checkbox' id='all-view' checked onchange='setAllView(this.checked)'>&#51204;&#52404; &#48372;&#44592;</label><input type='search' id='contract-search' class='search-input' placeholder='&#44228;&#50557;&#47749;&#183;&#44228;&#50557;&#44592;&#44288;&#183;&#44228;&#50557;&#45824;&#49345;&#51088; &#44160;&#49353;' aria-label='&#44228;&#50557;&#47749;&#183;&#44228;&#50557;&#44592;&#44288;&#183;&#44228;&#50557;&#45824;&#49345;&#51088; &#44160;&#49353;' oninput='setContractSearch(this.value)'><button type='button' class='action-btn secondary' onclick='clearContractSearch()'>&#44160;&#49353; &#52488;&#44592;&#54868;</button><input type='date' id='date-from-filter' class='date-input' aria-label='&#44228;&#50557;&#52404;&#44208;&#51068; &#49884;&#51089;&#51068;'><span class='range-note'>~</span><input type='date' id='date-to-filter' class='date-input' aria-label='&#44228;&#50557;&#52404;&#44208;&#51068; &#51333;&#47308;&#51068;'><button type='button' class='action-btn secondary' onclick='applyDateSearch()'>&#45216;&#51676; &#44160;&#49353;</button><button type='button' class='action-btn secondary' onclick='clearDateSearch()'>&#52488;&#44592;&#54868;</button><span class='date-presets'><button type='button' class='src-btn small' onclick=\"applyDatePreset('yesterday')\">어제</button><button type='button' class='src-btn small' onclick=\"applyDatePreset('week')\">이번 주</button><button type='button' class='src-btn small' onclick=\"applyDatePreset('month')\">이번 달</button></span></div>"
        "<div class='toolbar'><button type='button' id='admin-toggle' class='action-btn filter-toggle' onclick='setAdminMode(!adminMode)' title='삭제·지역 저장 동기화 같은 관리 기능을 켜고 끕니다'>관리 모드</button>"
        "<button type='button' id='delete-selected' class='action-btn danger admin-only' onclick='deleteSelected()'>&#49440;&#53469; &#49325;&#51228;</button>"
        "<button type='button' id='unsaved-only-btn' class='action-btn filter-toggle admin-only' aria-pressed='false' onclick='toggleUnsavedOnly()'>&#51648;&#50669; &#48120;&#51200;&#51109;&#47564; &#48372;&#44592;</button>"
        "<button type='button' id='sync-local' class='action-btn secondary admin-only' onclick='syncLocalToSupabase(this)'>&#47196;&#52972; &#51200;&#51109; &#46041;&#44592;&#54868;</button>"
        "<span id='filter-state' class='filter-state'>&#51648;&#50669; &#54596;&#53552; &#44732;&#51664;</span>"
        "<span class='toolbar-spacer'></span><span id='sync-status' class='sync-status'>Supabase sync pending.</span></div>"
        "<div class='pagination pagination-top'></div><div class='table-wrap'><table><thead><tr>"
        "<th class='select-cell'><input type='checkbox' aria-label='전체 선택' onclick='toggleAll(this)'></th><th>No</th>"
        "<th style='text-align:left' class='sortable' data-sort='name' onclick=\"setSort('name')\">계약명 <span class='sort-mark'></span></th>"
        "<th class='sortable' data-sort='region' onclick=\"setSort('region')\">지역 <span class='sort-mark'></span></th><th>세부지역</th><th>학교구분</th>"
        "<th class='sortable' data-sort='institution' onclick=\"setSort('institution')\">계약기관 <span class='sort-mark'></span></th>"
        "<th class='sortable' data-sort='counterpart' onclick=\"setSort('counterpart')\">계약대상자 <span class='sort-mark'></span></th>"
        "<th class='sortable tr' data-sort='amount' onclick=\"setSort('amount')\">금액 <span class='sort-mark'></span></th>"
        "<th class='sortable' data-sort='date' onclick=\"setSort('date')\">계약체결일 <span class='sort-mark'></span></th>"
        "</tr></thead><tbody id='tbody'>" + rows_html + "</tbody></table>"
        "<div class='no-result' id='no-result'>표시할 계약내역이 없습니다.</div></div>"
        "<div class='pagination pagination-bottom'></div></section>"
        "<section class='view g2bcols-view' data-view='g2bcols'><iframe id='g2b-frame' title='나라장터 전용 컬럼' src='about:blank' loading='lazy'></iframe></section>"
        "</div></div>"
        "<div class='footer'>로컬 파일 자동 생성 · " + esc(exported_at) + "</div>"
        "</div><script>" + js + "</script></body></html>"
    )

def save_cumulative_html(data):
    html_text = build_cumulative_html(data)
    with open(CUMULATIVE_HTML_FILE, "w", encoding="utf-8") as file:
        file.write(html_text)
    print("[html] saved: " + CUMULATIVE_HTML_FILE)
    with open(INDEX_HTML_FILE, "w", encoding="utf-8") as file:
        file.write(html_text)
    print("[html] saved: " + INDEX_HTML_FILE)
    return CUMULATIVE_HTML_FILE



def run_git(args, timeout=120):
    return subprocess.run(
        ["git"] + args,
        cwd=APP_DIR,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=timeout,
    )


def git_output(result):
    return (result.stdout or "").strip()


def publish_to_github(date_from, date_to, enabled=AUTO_GITHUB_UPLOAD):
    if not enabled:
        print("[github] skipped: auto upload is disabled")
        return False

    repo_check = run_git(["rev-parse", "--is-inside-work-tree"])
    if repo_check.returncode != 0:
        print("[github] skipped: this folder is not a configured Git repository.")
        print("[github] setup once: git init, git remote add origin <GitHub URL>, then git push -u origin main")
        return False

    remote = run_git(["remote", "get-url", "origin"])
    if remote.returncode != 0:
        print("[github] skipped: origin remote is not configured.")
        print(git_output(remote))
        return False

    sync = run_git(["pull", "--rebase", "--autostash", "origin", "main"], timeout=180)
    if sync.returncode != 0:
        print("[github] git pull failed:\n" + git_output(sync))
        return False

    files = [name for name in GITHUB_UPLOAD_FILES if os.path.exists(os.path.join(APP_DIR, name))]
    if not files:
        print("[github] skipped: no cumulative files found")
        return False

    add = run_git(["add"] + files)
    if add.returncode != 0:
        print("[github] git add failed:\n" + git_output(add))
        return False

    status = run_git(["status", "--porcelain", "--"] + files)
    if status.returncode != 0:
        print("[github] git status failed:\n" + git_output(status))
        return False
    if not git_output(status):
        print("[github] no changes to upload")
        return True

    msg = "Update S2B cumulative data " + display_date(date_from) + "~" + display_date(date_to)
    commit = run_git(["commit", "-m", msg])
    if commit.returncode != 0:
        print("[github] git commit failed:\n" + git_output(commit))
        return False

    push = run_git(["push"], timeout=180)
    if push.returncode != 0:
        print("[github] git push failed:\n" + git_output(push))
        print("[github] check GitHub login/token or run the first push manually.")
        return False

    print("[github] uploaded to GitHub")
    return True
def parse_args():
    parser = argparse.ArgumentParser(description="S2B 수의계약 로컬 누적 크롤러")
    parser.add_argument("--from", dest="date_from", help="검색 시작일: YYYYMMDD 또는 YYYY-MM-DD")
    parser.add_argument("--to", dest="date_to", help="검색 종료일: YYYYMMDD 또는 YYYY-MM-DD")
    parser.add_argument("--keywords", help="검색할 키워드를 쉼표로 지정합니다. 예: 국어,수학,영어")
    parser.add_argument("--batch-size", type=int, default=0, help="키워드를 몇 개씩 나눠 실행할지 지정합니다.")
    parser.add_argument("--batch-index", type=int, default=1, help="실행할 키워드 묶음 번호입니다. 1부터 시작합니다.")
    parser.add_argument("--page-delay-min", type=float, default=PAGE_DELAY_RANGE[0], help="Minimum delay between page requests in seconds.")
    parser.add_argument("--page-delay-max", type=float, default=PAGE_DELAY_RANGE[1], help="Maximum delay between page requests in seconds.")
    parser.add_argument("--keyword-delay-min", type=float, default=KEYWORD_DELAY_RANGE[0], help="Minimum delay between keyword searches in seconds.")
    parser.add_argument("--keyword-delay-max", type=float, default=KEYWORD_DELAY_RANGE[1], help="Maximum delay between keyword searches in seconds.")
    parser.add_argument("--backfill-excluded", help="쉼표로 지정한 단어 때문에 과거에 제외됐을 가능성이 있는 계약명만 다시 수집합니다. 예: 고등학교,체육")
    parser.add_argument("--chunk-days", type=int, default=DEFAULT_CHUNK_DAYS, help="긴 기간을 며칠 단위로 잘라 수집할지 지정합니다. 0이면 자르지 않습니다. 기본 " + str(DEFAULT_CHUNK_DAYS))
    parser.add_argument("--recrawl", action="store_true", help="원장에 완료 기록이 있어도 건너뛰지 않고 다시 수집합니다. 체크포인트도 무시합니다.")
    parser.add_argument("--coverage", action="store_true", help="키워드별 수집 완료 기간을 출력하고 종료합니다.")
    parser.add_argument("--mode", choices=(FETCH_MODE_EXCEL, FETCH_MODE_PAGES), default=DEFAULT_FETCH_MODE, help="excel: 엑셀 내보내기로 검색어·조각당 요청 2건 (기본). pages: 20건씩 페이지 넘김. (환경변수 S2B_FETCH_MODE)")
    parser.add_argument("--no-github-upload", action="store_false", dest="github_upload", default=AUTO_GITHUB_UPLOAD, help="Disable automatic GitHub upload after saving cumulative files.")
    parser.add_argument("--github-upload", action="store_true", dest="github_upload", help="Enable automatic GitHub upload after saving cumulative files.")
    return parser.parse_args()


def finalize_run(results, date_from, date_to, github_upload):
    # 누적 파일 반영 -> 완료 체크포인트 삭제 -> GitHub 업로드. 브라우저/자동 크롤러도 이 순서를 공유한다.
    data = update_cumulative_json(results, date_from, date_to)
    removed = clear_completed_checkpoints()
    if removed:
        print("[checkpoint] 누적 파일에 반영된 체크포인트 " + str(removed) + "개를 정리했습니다.")
    partial = list_partial_checkpoints()
    if partial:
        print("[checkpoint] 미완료 구간 " + str(len(partial)) + "개가 남아 있습니다. 같은 기간으로 다시 실행하면 이어서 수집합니다.")
    save_cumulative_html(data)
    try:
        publish_to_github(date_from, date_to, github_upload)
    except Exception as exc:
        print("[github] upload failed, but local files were saved: " + str(exc))
    return data


def main():
    print("=" * 55)
    print("  S2B local cumulative crawler")
    print("=" * 55)
    args = parse_args()
    if args.coverage:
        try:
            print_coverage(select_keywords(args))
        except ValueError as exc:
            print("[error] " + str(exc))
        return
    try:
        global PAGE_DELAY_RANGE, KEYWORD_DELAY_RANGE
        PAGE_DELAY_RANGE = validate_delay_range(args.page_delay_min, args.page_delay_max, "--page-delay")
        KEYWORD_DELAY_RANGE = validate_delay_range(args.keyword_delay_min, args.keyword_delay_max, "--keyword-delay")
        date_from, date_to = get_date_range_from_user(args)
        keywords = select_keywords(args)
        backfill_terms = parse_backfill_terms(args.backfill_excluded)
    except ValueError as exc:
        print("[error] " + str(exc))
        return
    results = fetch_all(date_from, date_to, keywords, backfill_terms, args.chunk_days, args.recrawl, args.mode)
    if backfill_terms and not results:
        print("[backfill] no matching records found; cumulative files were not changed.")
        print("done.")
        return
    finalize_run(results, date_from, date_to, args.github_upload)
    print("done.")


if __name__ == "__main__":
    main()

