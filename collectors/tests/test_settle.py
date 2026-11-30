"""aT 정산 수집기 테스트 (Y15, REQ-COL-001).

    docker compose -f infra/docker-compose.yml --profile collect run --rm collectors python -m unittest -v

API는 부르지 않는다 (http.get을 가짜로 바꾼다). DB 테스트는 test_weather의 DbTestCase를 쓴다.
"""
import json
import unittest
from datetime import date
from decimal import Decimal as D
from unittest import mock

from settle import at_settle
from tests.test_weather import DbTestCase


def row(day="2026-10-30", item=("03", "05"), grade="특", unit_nm="kg", unit_qty="4", qty="296", tot="1489500",
        low="15000", high="26000"):
    return {"trd_clcln_ymd": day, "whsl_mrkt_cd": "250001", "gds_lclsf_cd": item[0], "gds_mclsf_cd": item[1],
            "grd_nm": grade, "unit_nm": unit_nm, "unit_qty": unit_qty, "unit_tot_qty": qty, "totprc": tot,
            "lwprc": low, "hgprc": high}


def body(rows, total=None):
    return json.dumps({"response": {"header": {"resultCode": "00"},
                                    "body": {"items": {"item": rows}, "totalCount": len(rows) if total is None else total}}})


class AggUnitTest(unittest.TestCase):
    def agg(self, rows):
        a = at_settle.Agg("250001", {"0305": 5})
        for r in rows:
            a.add(r)
        return a

    def test_weighted_avg_min_max_and_all_grade(self):
        a = self.agg([row(qty="100", tot="1000000", low="8000", high="48000"),      # 10,000원/kg, kg당 2,000~12,000
                      row(qty="300", tot="1500000", low="12000", high="20000")])    # 5,000원/kg, kg당 3,000~5,000
        rows = {r["grade"]: r for r in a.rows()}
        self.assertEqual(set(rows), {"특", "ALL"})
        self.assertEqual(rows["ALL"]["avg_price"], D("6250.0"))   # (1,000,000+1,500,000) ÷ 400kg
        self.assertEqual((rows["ALL"]["min_price"], rows["ALL"]["max_price"]), (D("2000.0"), D("12000.0")))
        self.assertEqual(rows["ALL"]["volume_kg"], D("400.0"))

    def test_grades_split_and_all_sums_them(self):
        a = self.agg([row(grade="특", qty="100", tot="1000000"), row(grade="상", qty="100", tot="500000")])
        rows = {r["grade"]: r for r in a.rows()}
        self.assertEqual((rows["특"]["avg_price"], rows["상"]["avg_price"], rows["ALL"]["avg_price"]),
                         (D("10000.0"), D("5000.0"), D("7500.0")))

    def test_skips_and_counts(self):
        a = self.agg([row(item=("99", "99")), row(unit_nm="개"), row(qty="0"), row(tot="-5"), row(qty="abc"), row()])
        self.assertEqual(dict(a.skipped), {"item_없음": 1, "kg_아님": 1, "물량·금액_0이하": 2, "값_오류": 1})
        self.assertEqual(len(a.rows()), 2)   # 정상 1행 → 등급 + ALL

    def test_forecast_item_keeps_domestic_only(self):
        """예측 품목(domestic_only)은 수입산 행을 건너뛴다: 소분류에 '수입'이 있거나 산지가 국내 시도가 아니다 (K63)."""
        rows = [{**row(qty="100", tot="1000000"), "plor_nm": "경상북도 영주시", "gds_sclsf_nm": "부사"},
                {**row(qty="100", tot="1000000"), "plor_nm": "", "gds_sclsf_nm": "기타"},              # 산지가 비면 국산으로 본다
                {**row(qty="100", tot="100000"), "plor_nm": "중국", "gds_sclsf_nm": "기타"},
                {**row(qty="100", tot="100000"), "plor_nm": "수입산", "gds_sclsf_nm": "기타"},
                {**row(qty="100", tot="100000"), "plor_nm": "전라남도 무안군", "gds_sclsf_nm": "양파(수입)"}]
        a = at_settle.Agg("250001", {"0305": 5}, domestic_only={"0305"})
        for r in rows:
            a.add(r)
        self.assertEqual(dict(a.skipped), {"수입산": 3})
        self.assertEqual({r["grade"]: r["volume_kg"] for r in a.rows()}["ALL"], D("200.0"))

        b = self.agg(rows)   # 예측 품목이 아니면 수입산도 합친다
        self.assertEqual(dict(b.skipped), {})
        self.assertEqual({r["grade"]: r["volume_kg"] for r in b.rows()}["ALL"], D("500.0"))

    def test_month_chunks(self):
        self.assertEqual(list(at_settle.month_chunks(date(2026, 11, 20), date(2027, 1, 3))), [
            (date(2026, 11, 20), date(2026, 11, 30)), (date(2026, 12, 1), date(2026, 12, 31)),
            (date(2027, 1, 1), date(2027, 1, 3))])

    def test_parse_single_item_object_and_error(self):
        rows, total = at_settle.parse(body(row(), total=1))   # 1건이면 리스트가 아니라 객체로 온다
        self.assertEqual((len(rows), total), (1, 1))
        with self.assertRaises(at_settle.datagokr.ApiError):
            at_settle.parse("<xml>serviceKey=ABC</xml>")


class MainTest(unittest.TestCase):
    def test_default_is_yesterday_only(self):
        with mock.patch.object(at_settle, "yesterday", return_value=date(2026, 11, 13)), \
                mock.patch.object(at_settle, "collect") as c:
            c.return_value.rows = c.return_value.api_calls = 0
            c.return_value.skipped = {}
            at_settle.main([])
        c.assert_called_once_with(date(2026, 11, 13), date(2026, 11, 13))

    def test_national_flag_uses_national_collect(self):
        with mock.patch.object(at_settle, "yesterday", return_value=date(2026, 11, 13)), \
                mock.patch.object(at_settle, "collect") as c, mock.patch.object(at_settle, "collect_national") as n:
            n.return_value.rows = n.return_value.api_calls = 0
            n.return_value.skipped = {}
            at_settle.main(["--national", "--backfill"])
            at_settle.main(["--national", "--backfill", "--item", "0501", "--item", "0502"])
            with self.assertRaises(SystemExit):   # --item은 --national 전용
                at_settle.main(["--item", "0501"])
        c.assert_not_called()
        self.assertEqual(n.call_args_list, [mock.call(at_settle.BACKFILL_FROM, date(2026, 11, 13), only=None),
                                            mock.call(at_settle.BACKFILL_FROM, date(2026, 11, 13), only=["0501", "0502"])])

    def test_preload_flag_needs_item(self):
        """--preload는 --national --item과 함께만 쓴다 (전 품목을 실수로 2018년부터 받지 않게, K63)."""
        with mock.patch.object(at_settle, "yesterday", return_value=date(2026, 12, 1)), \
                mock.patch.object(at_settle, "collect_national") as n:
            n.return_value.rows = n.return_value.api_calls = 0
            n.return_value.skipped = {}
            at_settle.main(["--national", "--backfill", "--preload", "--item", "0803"])
            with self.assertRaises(SystemExit):
                at_settle.main(["--national", "--backfill", "--preload"])
            at_settle.main(["--national", "--start", "2026-11-25", "--replace", "--item", "0803"])
            with self.assertRaises(SystemExit):
                at_settle.main(["--national", "--replace"])
        self.assertEqual(n.call_args_list, [
            mock.call(at_settle.BACKFILL_FROM, date(2026, 12, 1), only=["0803"], preload=True),
            mock.call(date(2026, 11, 25), date(2026, 12, 1), only=["0803"], replace=True)])

    def test_all_items_flag_uses_collect_all(self):
        with mock.patch.object(at_settle, "yesterday", return_value=date(2026, 11, 13)), \
                mock.patch.object(at_settle, "collect_all") as a:
            a.return_value.rows = a.return_value.api_calls = 0
            a.return_value.skipped = {}
            at_settle.main(["--all-items", "--start", "2026-09-21"])
        a.assert_called_once_with(date(2026, 9, 21), date(2026, 11, 13))
        with self.assertRaises(SystemExit):   # --national과 같이 쓸 수 없다
            at_settle.main(["--all-items", "--national"])


class SettleDbTest(DbTestCase):
    """완료 기준: 같은 기간을 두 번 돌려도 settle_price 행이 늘지 않고, 시장 하나가 실패해도 나머지는 저장된다."""

    TABLES = ["collect_log", "market", "item", "settle_price"]

    def setUp(self):
        super().setUp()
        self.sql("INSERT INTO market (market_id, name, sido, lat, lng, is_collect, is_reference) VALUES "
                 "('250001', '대전오정', '대전', 36.4, 127.4, 1, 0), ('110001', '서울가락', '서울', 37.5, 127.1, 0, 1), "
                 "('999999', '제외', '서울', 37.5, 127.1, 0, 0)")
        self.sql("INSERT INTO item (item_id, at_code, name, category, is_storable, is_forecast) VALUES "
                 "(5, '0305', '강낭콩', '두류', 0, 0)")

    def fake(self, responses):
        """시장 코드 → 응답 본문. 요청에 쓰인 시장을 self.asked에 모은다."""
        self.asked = []

        def respond(params):
            m = params["cond[whsl_mrkt_cd::EQ]"]
            self.asked.append(m)
            return responses[m]
        return self.fake_get(respond)

    def test_run_twice_no_duplicates(self):
        with self.fake({"250001": body([row(), row(grade="상")]), "110001": body([])}):
            at_settle.collect(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn)
            run = at_settle.collect(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn)

        self.assertEqual(sorted(self.asked), ["110001", "110001", "250001", "250001"])   # 제외 시장은 부르지 않는다
        self.assertEqual(self.sql("SELECT CAST(trade_date AS CHAR), market_id, item_id, grade, avg_price, volume_kg "
                                  "FROM settle_price ORDER BY grade"),
                         (("2026-10-30", "250001", 5, "ALL", D("5032.1"), D("592.0")),
                          ("2026-10-30", "250001", 5, "상", D("5032.1"), D("296.0")),
                          ("2026-10-30", "250001", 5, "특", D("5032.1"), D("296.0"))))
        self.assertEqual(run.rows, 3)

    def test_rerun_updates_corrected_values(self):
        with self.fake({"250001": body([row(tot="1000000", qty="100")]), "110001": body([])}):
            at_settle.collect(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn)
        with self.fake({"250001": body([row(tot="2000000", qty="100")]), "110001": body([])}):   # 정정된 값
            at_settle.collect(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn)
        self.assertEqual(self.sql("SELECT COUNT(*), MAX(avg_price) FROM settle_price"), ((2, D("20000.0")),))

    def test_request_uses_dashed_dates_and_market_condition(self):
        sent = []
        with self.fake_get(lambda p: sent.append(p) or body([])):
            at_settle.collect(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn)
        self.assertEqual({(p["cond[trd_clcln_ymd::GTE]"], p["cond[trd_clcln_ymd::LTE]"]) for p in sent},
                         {("2026-10-30", "2026-10-30")})   # YYYYMMDD나 EQ는 오류 없이 0건이 온다
        self.assertTrue(all(p["cond[whsl_mrkt_cd::EQ]"] for p in sent))   # 시장 조건이 없어도 0건

    def test_kg_price_unit(self):
        with self.fake({"250001": body([row()]), "110001": body([])}):
            at_settle.collect(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn)
        # 1,489,500원 ÷ 296kg = 5,032.1원/kg (포장 1개 가격이 아니라 kg당), 최저 15,000÷4kg
        self.assertEqual(self.sql("SELECT avg_price, min_price, max_price FROM settle_price WHERE grade = 'ALL'"),
                         ((D("5032.1"), D("3750.0"), D("6500.0")),))

    def test_pages_are_merged(self):
        pages = [body([row(qty="100", tot="1000000")], total=2), body([row(qty="100", tot="500000")], total=2)]
        with self.fake_get(lambda p: pages[p["pageNo"] - 1] if p["cond[whsl_mrkt_cd::EQ]"] == "250001" else body([])):
            run = at_settle.collect(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn)
        self.assertEqual(self.sql("SELECT avg_price FROM settle_price WHERE grade = 'ALL'"), ((D("7500.0"),),))
        self.assertEqual(run.api_calls, 3)   # 오정 2페이지 + 가락 1

    def test_one_market_fails_partial(self):
        with self.fake({"250001": body([row()]), "110001": "<xml>serviceKey=SECRET</xml>"}):
            run = at_settle.collect(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn)
        self.assertEqual(run.rows, 2)
        (status, msg), = self.sql("SELECT status, error_msg FROM collect_log")
        self.assertEqual(status, "partial")
        self.assertIn("시장 110001", msg)
        self.assertNotIn("SECRET", msg)

    def test_error_result_code_fails_not_zero_rows(self):
        err = json.dumps({"response": {"header": {"resultCode": "30", "resultMsg": "KEY ERROR"}, "body": {"totalCount": 0}}})
        with self.fake({"250001": err, "110001": body([])}):
            at_settle.collect(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn)
        (status, msg), = self.sql("SELECT status, error_msg FROM collect_log")
        self.assertEqual((status, "resultCode 30" in msg), ("partial", True))

    def test_limit_stops_with_resume_point_and_months_finish_first(self):
        """한도에 걸리면 멈춘 달을 알려 주고, 그 달 앞은 모든 시장이 끝나 있다 (--start로 이어 받아도 빈 구간 없음)."""
        from common.collect_log import LimitReached
        self.sql("INSERT INTO collect_log (source, target_date, started_at, finished_at, status, row_count, api_calls) "
                 "VALUES ('at_settle', '2026-10-01', UTC_TIMESTAMP(), UTC_TIMESTAMP(), 'success', 0, %s)",
                 (at_settle.DAILY_LIMIT - 3,))   # 오늘 3건만 더 부를 수 있다 → 9월 2시장 + 10월 첫 시장에서 멈춘다
        with self.fake_get(lambda p: body([row(day=p["cond[trd_clcln_ymd::GTE]"])])):
            with self.assertRaisesRegex(LimitReached, "--start 2026-10-01"):
                at_settle.collect(date(2026, 9, 1), date(2026, 10, 31), conn=self.conn)
        self.assertEqual(self.sql("SELECT DISTINCT CAST(trade_date AS CHAR), market_id FROM settle_price "
                                  "ORDER BY 1, 2"),
                         (("2026-09-01", "110001"), ("2026-09-01", "250001"), ("2026-10-01", "110001")))

    def test_bad_rows_are_skipped_not_fatal(self):
        bad = [row(day="2026-09-01"), {**row(), "trd_clcln_ymd": None}, {k: v for k, v in row().items() if k != "trd_clcln_ymd"}]
        with self.fake({"250001": body(bad), "110001": body([])}):
            at_settle.collect(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn)
        self.assertEqual(self.sql("SELECT status FROM collect_log"), (("success",),))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM settle_price"), ((0,),))   # 기간 밖·누락 행은 저장하지 않는다

    def test_national_forecast_items_by_market(self):
        """전국 모드: 예측 품목만 품목 조건으로 부르고, 응답 행의 시장별로 저장한다. 등록되지 않은 시장은 건너뛴다."""
        self.sql("INSERT INTO item (item_id, at_code, name, category, is_storable, is_forecast) VALUES "
                 "(10, '0601', '사과', '과일류', 1, 1)")
        apple = dict(item=("06", "01"))
        resp = body([{**row(**apple), "whsl_mrkt_cd": "250001"}, {**row(**apple), "whsl_mrkt_cd": "999999"},
                     {**row(**apple), "whsl_mrkt_cd": "123456"}])   # 123456은 market에 없다
        sent = []
        with self.fake_get(lambda p: sent.append(p) or resp):
            at_settle.collect_national(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn)
            run = at_settle.collect_national(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn)

        self.assertEqual(len(sent), 2)   # 예측 품목 1개 × 한 달 × 두 번 (강낭콩은 부르지 않는다)
        self.assertEqual({(p["cond[gds_lclsf_cd::EQ]"], p["cond[gds_mclsf_cd::EQ]"]) for p in sent}, {("06", "01")})
        self.assertNotIn("cond[whsl_mrkt_cd::EQ]", sent[0])
        self.assertEqual(self.sql("SELECT market_id, item_id, COUNT(*) FROM settle_price GROUP BY market_id, item_id "
                                  "ORDER BY market_id"),
                         (("250001", 10, 2), ("999999", 10, 2)))   # 등급 + ALL, 두 번 돌려도 그대로
        self.assertEqual(dict(run.skipped), {"시장_없음": 1})

    def test_all_items_national_by_day(self):
        """전 품목 전국 모드(K32): 품목 조건 없이 하루에 한 번씩 부르고, 등록된 시장·품목만 저장한다. 다시 돌려도 행이 같다."""
        self.sql("INSERT INTO item (item_id, at_code, name, category, is_storable, is_forecast) VALUES "
                 "(10, '0601', '사과', '과일류', 1, 1)")

        def respond(p):
            sent.append(p)
            d = p["cond[trd_clcln_ymd::GTE]"]
            return body([{**row(day=d), "whsl_mrkt_cd": "999999"},                 # is_collect가 아닌 시장도 저장
                         {**row(day=d, item=("06", "01")), "whsl_mrkt_cd": "250001"},
                         {**row(day=d), "whsl_mrkt_cd": "123456"},                 # market에 없다
                         {**row(day=d, item=("99", "99")), "whsl_mrkt_cd": "250001"}])   # item에 없다
        sent = []
        with self.fake_get(respond):
            at_settle.collect_all(date(2026, 10, 30), date(2026, 10, 31), conn=self.conn)
            run = at_settle.collect_all(date(2026, 10, 30), date(2026, 10, 31), conn=self.conn)

        self.assertEqual([(p["cond[trd_clcln_ymd::GTE]"], p["cond[trd_clcln_ymd::LTE]"]) for p in sent],
                         [("2026-10-30", "2026-10-30"), ("2026-10-31", "2026-10-31")] * 2)   # 하루에 한 번
        self.assertFalse(any(k.startswith("cond[gds_") or k == "cond[whsl_mrkt_cd::EQ]" for k in sent[0]))
        self.assertEqual(self.sql("SELECT market_id, item_id, COUNT(*) FROM settle_price GROUP BY market_id, item_id "
                                  "ORDER BY market_id"),
                         (("250001", 10, 4), ("999999", 5, 4)))   # 2일 × (등급 + ALL), 두 번 돌려도 그대로
        self.assertEqual(dict(run.skipped), {"시장_없음": 2, "item_없음": 2})
        self.assertEqual(run.api_calls, 2)

    def test_national_only_given_items(self):
        """전국 모드 --item(K28): 새로 켠 예측 품목만 부른다. 예측 품목이 아닌 코드를 주면 아무것도 부르지 않고 멈춘다."""
        self.sql("INSERT INTO item (item_id, at_code, name, category, is_storable, is_forecast) VALUES "
                 "(10, '0601', '사과', '과일류', 1, 1), (8, '0501', '감자', '서류', 1, 1)")
        sent = []
        with self.fake_get(lambda p: sent.append(p) or body([])):
            at_settle.collect_national(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn, only=["0501"])
            with self.assertRaisesRegex(RuntimeError, "0302"):
                at_settle.collect_national(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn, only=["0302"])
        self.assertEqual([(p["cond[gds_lclsf_cd::EQ]"], p["cond[gds_mclsf_cd::EQ]"]) for p in sent], [("05", "01")])

    def test_national_preload_item_not_yet_forecast(self):
        """켜기 전 미리 적재(K63): 예측 품목이 아닌 품목도 --item으로 받고, 수입산은 빼고 저장한다. 품목 없이는 못 쓴다."""
        resp = body([{**row(qty="100", tot="1000000"), "plor_nm": "충청남도 부여군"},
                     {**row(qty="100", tot="100000"), "plor_nm": "중국"}])
        with self.fake_get(lambda p: resp):
            with self.assertRaisesRegex(RuntimeError, "is_forecast"):   # preload 없이는 지금처럼 막는다
                at_settle.collect_national(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn, only=["0305"])
            with self.assertRaisesRegex(RuntimeError, "--item"):
                at_settle.collect_national(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn, preload=True)
            run = at_settle.collect_national(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn, only=["0305"],
                                             preload=True)
        self.assertEqual(self.sql("SELECT volume_kg FROM settle_price WHERE grade = 'ALL'"), ((D("100.0"),),))
        self.assertEqual(dict(run.skipped), {"수입산": 1})

    def test_national_replace_removes_rows_not_in_response(self):
        """--replace(K63): 그 품목·기간의 기존 행을 지우고 넣는다. 수입산만 있던 행이 남지 않고, 다른 품목·기간 밖은 그대로다."""
        self.sql("INSERT INTO item (item_id, at_code, name, category, is_storable, is_forecast) VALUES "
                 "(10, '0601', '사과', '과일류', 1, 1)")
        self.sql("INSERT INTO settle_price (trade_date, market_id, item_id, grade, avg_price, min_price, max_price, volume_kg) VALUES "
                 "('2026-10-30', '250001', 5, '수입', 900, 900, 900, 50), "      # 이번 응답에 없는 등급 → 지워진다
                 "('2026-09-30', '250001', 5, '특', 900, 900, 900, 50), "        # 기간 밖 → 그대로
                 "('2026-10-30', '250001', 10, '특', 900, 900, 900, 50)")        # 다른 품목 → 그대로
        with self.fake_get(lambda p: body([row()])):
            with self.assertRaisesRegex(RuntimeError, "--item"):
                at_settle.collect_national(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn, replace=True)
            run = at_settle.collect_national(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn, only=["0305"],
                                             preload=True, replace=True)
        self.assertEqual(self.sql("SELECT CAST(trade_date AS CHAR), item_id, grade FROM settle_price ORDER BY trade_date, item_id, grade"),
                         (("2026-09-30", 5, "특"), ("2026-10-30", 5, "ALL"), ("2026-10-30", 5, "특"), ("2026-10-30", 10, "특")))
        self.assertEqual(run.skipped["기존_행_삭제"], 1)

    def test_national_without_forecast_item_fails(self):
        with self.assertRaisesRegex(RuntimeError, "is_forecast"):
            at_settle.collect_national(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn)

    def test_no_market_fails(self):
        self.sql("DELETE FROM market")
        with self.assertRaisesRegex(RuntimeError, "비어 있다"):
            at_settle.collect(date(2026, 10, 30), date(2026, 10, 30), conn=self.conn)
        self.assertEqual(self.sql("SELECT status FROM collect_log"), (("fail",),))


if __name__ == "__main__":
    unittest.main()
