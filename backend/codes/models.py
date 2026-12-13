from django.db import models


# 시장 (erd.md 2.1)
class Market(models.Model):
    # market_id: aT 시장 코드 (PK)
    market_id = models.CharField(max_length=6, primary_key=True)
    # name: 시장 이름
    name = models.CharField(max_length=50)
    # sido: 시도
    sido = models.CharField(max_length=20)
    # lat: 위도
    lat = models.DecimalField(max_digits=9, decimal_places=6)
    # lng: 경도
    lng = models.DecimalField(max_digits=9, decimal_places=6)

    # is_collect: 수집 대상 시장인지
    is_collect = models.BooleanField(default=False)
    # is_reference: 참고용 시장인지 (가락)
    is_reference = models.BooleanField(default=False)

    class Meta:
        db_table = 'market'


# 품목. 출처마다 코드가 달라 한 행에 모아 둔다 (erd.md 2.1)
class Item(models.Model):
    # item_id: 품목 번호 (자동 증가 PK)
    item_id = models.AutoField(primary_key=True)
    # at_code: aT 품목 코드 (중복 불가)
    at_code = models.CharField(max_length=10, unique=True)
    # name: 품목 이름
    name = models.CharField(max_length=50)
    # category: 품목 분류 (과일, 채소 등)
    category = models.CharField(max_length=20)

    # is_storable: 저장 후 출하 시점을 고를 수 있는 품목인지
    is_storable = models.BooleanField(default=False)
    # is_forecast: 가격 예측을 제공하는 품목인지 (K63부터 저장성 4주 + 단기 1~2주, 27개 품목. 목록은 fixtures/items.json)
    is_forecast = models.BooleanField(default=False)
    # is_hidden: 품목 목록·검색에서 숨길지 ('기타'처럼 이름만으로 무엇인지 알 수 없는 품목). 가격 수집·조회는 그대로 한다.
    # 수집기가 SQL로 직접 INSERT하므로 DB에도 기본값을 둔다 (db_default)
    is_hidden = models.BooleanField(default=False, db_default=False)
    # hs_code: 관세청 HS 코드 (수입량 알림용, 비어도 됨)
    hs_code = models.CharField(max_length=10, null=True, blank=True)
    # ncpms_crop_code: NCPMS 작물 코드 (비어도 됨)
    ncpms_crop_code = models.CharField(max_length=10, null=True, blank=True)
    # nongsaro_code: 농사로 품목 코드 (비어도 됨)
    nongsaro_code = models.CharField(max_length=10, null=True, blank=True)

    class Meta:
        db_table = 'item'


# ASOS 기상 관측소 (erd.md 2.1)
class WeatherStation(models.Model):
    # station_id: ASOS 지점 번호 (PK). 자동 증가가 아니라 기상청 번호를 그대로 쓴다
    station_id = models.IntegerField(primary_key=True)
    # name: 지점 이름
    name = models.CharField(max_length=30)
    # sido: 시도
    sido = models.CharField(max_length=20)
    # lat: 위도
    lat = models.DecimalField(max_digits=9, decimal_places=6)
    # lng: 경도
    lng = models.DecimalField(max_digits=9, decimal_places=6)

    class Meta:
        db_table = 'weather_station'


# 공휴일·명절 (erd.md 2.1)
class Holiday(models.Model):
    # holiday_date: 날짜 (PK)
    holiday_date = models.DateField(primary_key=True)
    # name: 이름 (설날, 추석 등)
    name = models.CharField(max_length=30)

    class Meta:
        db_table = 'holiday'


# 시장 휴장일. 직접 입력한다 (erd.md 2.1)
class MarketClosure(models.Model):
    # market: 시장 FK. 시장을 삭제하면 그 시장의 휴장일도 함께 삭제된다 (DB 컬럼은 market_id)
    market = models.ForeignKey(Market, on_delete=models.CASCADE)
    # closure_date: 휴장일
    closure_date = models.DateField()
    # reason: 휴장 사유. 직접 입력하는 값이라 사유를 몰라도 날짜만 넣을 수 있게 비어도 된다
    reason = models.CharField(max_length=50, null=True, blank=True)
    # pk: (market, closure_date) 복합 PK. 같은 시장의 같은 날을 두 번 등록할 수 없다
    pk = models.CompositePrimaryKey('market', 'closure_date')

    class Meta:
        db_table = 'market_closure'


# 품목별 주산지. 정산정보 원산지로 만들고 가까운 관측소를 연결한다 (erd.md 2.1)
class ItemProducingArea(models.Model):
    # item: 품목 FK. 품목을 삭제하면 주산지도 함께 삭제된다 (DB 컬럼은 item_id)
    item = models.ForeignKey(Item, on_delete=models.CASCADE)
    # sido: 주산지 시도
    sido = models.CharField(max_length=20)
    # sigungu: 주산지 시군구
    sigungu = models.CharField(max_length=20)
    # station: 가장 가까운 ASOS 관측소 FK. 주산지가 쓰는 관측소는 지울 수 없게 막는다 (PROTECT)
    station = models.ForeignKey(WeatherStation, on_delete=models.PROTECT)
    # volume_share: 최근 물량 비중 (%)
    volume_share = models.DecimalField(max_digits=5, decimal_places=2)
    # pk: (item, sido, sigungu) 복합 PK. 품목마다 같은 주산지를 두 번 등록할 수 없다
    pk = models.CompositePrimaryKey('item', 'sido', 'sigungu')

    class Meta:
        db_table = 'item_producing_area'

# 기상특보 구역. 특보(weather_warning.region_code)를 주산지·회원의 시도·시군구에 잇는다 (erd.md 2.1, REQ-ALT-001)
# 데이터는 기상청 특보구역코드 엑셀로 만든 codes/fixtures/warning_zone.json을 마이그레이션 0006이 넣는다
class WarningZone(models.Model):
    # region_code: 특보구역 코드 (PK). 기상청 코드를 그대로 쓴다 (예: L1011400)
    region_code = models.CharField(max_length=10, primary_key=True)
    # name: 특보구역 이름 (예: 가평군, 평창군평지, 강원북부앞바다)
    name = models.CharField(max_length=50)
    # sido: 시도 (프로젝트 표기). 해상 구역은 비어 있다 → 알림 대상이 아니다
    sido = models.CharField(max_length=20, null=True, blank=True)
    # sigungu: 시군구. 비어 있으면 시도 전체로 본다 (서울동남권 같은 광역시 권역, 시도 단위 구역)
    sigungu = models.CharField(max_length=20, null=True, blank=True)

    class Meta:
        db_table = 'warning_zone'
