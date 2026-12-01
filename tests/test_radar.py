"""Pruebas sin red: base de datos temporal y API, yt-dlp e IA simulados."""
import json
import os
import tempfile
import unittest
from datetime import timedelta
from unittest import mock

_tmp = tempfile.mkdtemp()
os.environ["RADAR_DB"] = os.path.join(_tmp, "test.db")

from radar import ai, config, db, discovery, jobs, metrics, migrate, niches, query, rules, scan, youtube_api  # noqa: E402
from radar.util import iso, now  # noqa: E402

CID = "UC" + "a" * 22


def ago(**kw):
    return iso(now() - timedelta(**kw))


def vid(i):
    return f"vid{i:08d}"


def api_channel(cid, subs=1000, views=100_000, count=50, age=30):
    return {"id": cid, "snippet": {"title": "Canal", "publishedAt": ago(days=age), "description": "ancient history"},
            "statistics": {"subscriberCount": str(subs), "viewCount": str(views), "videoCount": str(count)},
            "contentDetails": {"relatedPlaylists": {"uploads": "UU"}},
            "topicDetails": {"topicCategories": ["https://en.wikipedia.org/wiki/Knowledge"]}}


def api_video(v, cid=CID, duration="PT10M", views=20_000, live="none"):
    return {"id": v, "snippet": {"channelId": cid, "title": "Ancient Rome explained", "publishedAt": ago(days=3),
                                 "liveBroadcastContent": live},
            "statistics": {"viewCount": str(views)}, "contentDetails": {"duration": duration}}


class Base(unittest.TestCase):
    def setUp(self):
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(config.DB_PATH + suffix):
                os.remove(config.DB_PATH + suffix)
        self.con = db.init()
        self.addCleanup(self.con.close)

    def channel(self, cid=CID, **kw):
        row = {"id": cid, "title": "Canal", "created_at": ago(days=30), "subscribers": 1000, "total_views": 100_000,
               "video_count": 50, "status": "radar", "radar_since": iso(), **kw}
        db.upsert(self.con, "channels", "id", row)
        self.con.commit()
        return cid

    def video(self, v, cid=CID, views=1000, seconds=600):
        db.upsert(self.con, "videos", "id", {"id": v, "channel_id": cid, "title": "t " + v, "views": views,
                                             "duration_seconds": seconds, "published_at": ago(days=2)})
        self.con.commit()

    def status(self, cid=CID):
        return tuple(self.con.execute("SELECT status, status_reason FROM channels WHERE id=?", (cid,)).fetchone())

    def snapshot(self, taken_at, views, subs=1000, cid=CID):
        self.con.execute("INSERT INTO channel_snapshots VALUES (?,?,?,?,?)", (cid, taken_at, subs, views, 50))
        self.con.commit()


class FilterTests(Base):
    def test_ytdlp_prefilter(self):
        base = {"id": vid(1), "url": "https://www.youtube.com/watch?v=x", "duration": 600}
        self.assertTrue(discovery.keep(base))
        self.assertTrue(discovery.keep({**base, "duration": None}))
        self.assertFalse(discovery.keep({**base, "duration": 240}))
        self.assertTrue(discovery.keep({**base, "duration": 241}))
        self.assertFalse(discovery.keep({**base, "url": "https://www.youtube.com/shorts/x"}))
        self.assertFalse(discovery.keep({**base, "live_status": "is_live"}))

    def test_ytdlp_never_downloads(self):
        opts = discovery.options(50)
        self.assertTrue(opts["extract_flat"] and opts["skip_download"])

    def test_api_validation(self):
        self.assertEqual(youtube_api.duration_seconds("P1DT1H1M1S"), 90061)
        self.assertEqual(youtube_api.parse_video(api_video(vid(1), duration="PT4M"))[1], "short")
        self.assertEqual(youtube_api.parse_video(api_video(vid(1), live="live"))[1], "live")
        self.assertEqual(youtube_api.parse_video(api_video(vid(1), duration="PT4M1S"))[0]["duration_seconds"], 241)

    def test_search_list_is_blocked(self):
        with self.assertRaises(ValueError):
            youtube_api.call("search", q="x")

    def test_cache_24h_and_channel_tab(self):
        calls = []

        def fake(url, limit):
            calls.append(url)
            return {"entries": [{"id": vid(1), "duration": 600}]}
        with mock.patch.object(discovery, "PAUSE", (0, 0)):
            discovery.search("x", extract=fake)
            self.assertEqual(len(discovery.search("x", extract=fake)), 1)
            discovery.channel_videos(CID, extract=fake)
        self.assertEqual(calls, ["ytsearch50:x", f"https://www.youtube.com/channel/{CID}/videos"])

    def test_429_stops(self):
        def fake(url, limit):
            raise Exception("HTTP Error 429: Too Many Requests")
        with mock.patch.object(discovery, "PAUSE", (0, 0)), mock.patch.object(discovery, "BACKOFF", (0, 0)):
            with self.assertRaises(discovery.Blocked):
                discovery.search("y", extract=fake)


class RuleTests(Base):
    def test_outlier_needs_10000_views_in_both_ratios(self):
        # 9.999 visitas con 100 suscriptores y media 100 es ~100x pero no llega al mínimo
        r = config.DEFAULT_RULES
        self.assertFalse(metrics.outlier(9999, 100, 100, r)[3])
        self.assertFalse(metrics.outlier(9999, None, 100, r)[3])
        self.assertTrue(metrics.outlier(10_000, None, 100, r)[3])
        self.assertTrue(metrics.outlier(10_000, 100, None, r)[3])
        self.channel(subscribers=100, total_views=5000)
        self.video(vid(1), views=9999)
        rules.apply(self.con)
        self.assertEqual(self.status(), ("radar", ""))
        self.video(vid(1), views=10_000)
        rules.apply(self.con)
        self.assertEqual(self.status(), ("tracking", "opportunity"))

    def test_big_views_track_only_young(self):
        self.channel(created_at=ago(days=200), total_views=10_000_000)
        self.video(vid(1), views=30_000)
        rules.apply(self.con)
        self.assertEqual(self.status()[0], "radar")

    def test_giant_old_and_locked(self):
        self.channel(subscribers=600_000)
        self.channel("UCold", created_at=ago(days=800))
        self.channel("UClock", subscribers=600_000, status="tracking", status_locked=1, status_reason="manual")
        rules.apply(self.con)
        self.assertEqual(self.status(), ("discarded", "giant"))
        self.assertEqual(self.status("UCold"), ("discarded", "old"))
        self.assertEqual(self.status("UClock"), ("tracking", "manual"))

    def test_stale_needs_real_measurements(self):
        self.channel(radar_since=ago(days=20))
        self.snapshot(ago(days=20), 100_000)
        rules.apply(self.con)
        self.assertEqual(self.status()[0], "radar")
        self.snapshot(iso(), 100_100)
        rules.apply(self.con)
        self.assertEqual(self.status(), ("discarded", "stale"))

    def test_spike_promotes(self):
        self.channel(created_at=ago(days=400), total_views=130_000)
        self.video(vid(1), views=2000)
        self.snapshot(ago(hours=24), 100_000)
        self.snapshot(iso(), 130_000)
        rules.apply(self.con)
        self.assertEqual(self.status(), ("tracking", "spike"))

    def test_gain(self):
        snaps = [{"taken_at": ago(hours=48), "views": 100}, {"taken_at": ago(hours=24), "views": 300},
                 {"taken_at": iso(), "views": 900}]
        self.assertEqual(metrics.gain(snaps, "views", 24), 600)
        self.assertEqual(metrics.gain(snaps, "views", 48), 800)
        self.assertIsNone(metrics.gain(snaps, "views", 168))
        # una sola medición de hace 28 h no basta para inventar las de 48 h
        two = [{"taken_at": ago(hours=28), "views": 0}, {"taken_at": iso(), "views": 2800}]
        self.assertEqual(metrics.gain(two, "views", 24), 2400)
        self.assertIsNone(metrics.gain(two, "views", 48))
        self.assertAlmostEqual(metrics.recent_vph(snaps), 25, places=1)

    def test_database_rejects_short_videos(self):
        self.channel()
        with self.assertRaises(Exception):
            self.video(vid(9), seconds=240)


class FlowTests(Base):
    def fake_call(self, endpoint, **p):
        ids = p["id"].split(",")
        self.assertLessEqual(len(ids), 50)
        if endpoint == "channels":
            self.assertIn("topicDetails", p["part"])
            return {"items": [api_channel(i) for i in ids]}
        return {"items": [api_video(i, duration="PT2M" if i == vid(2) else "PT10M") for i in ids]}

    def test_search_and_refresh(self):
        found = [{"id": vid(1), "duration": 600}, {"id": vid(2), "duration": None}]
        with mock.patch.object(youtube_api, "call", self.fake_call), \
                mock.patch.object(discovery, "search", return_value=found), \
                mock.patch.object(discovery, "channel_videos", return_value=[{"id": vid(3)}]), \
                mock.patch.object(scan, "face_check"):
            stats = scan.search(jobs.Job("search", ""), ["ancient history"])
            self.assertEqual((stats["new_channels"], stats["new_videos"]), (1, 1))
            self.assertEqual(self.status()[0], "tracking")
            self.assertEqual(self.con.execute("SELECT niche FROM channels").fetchone()[0], "Historia")
            self.assertEqual(self.con.execute("SELECT id FROM rejected_videos").fetchone()[0], vid(2))
            out = scan.refresh(jobs.Job("refresh", ""))
        self.assertEqual(out["new_videos"], 1)
        self.assertIsNotNone(db.get_setting(self.con, "last_refresh"))
        # dos mediciones en menos de una hora no duplican snapshots
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM channel_snapshots").fetchone()[0], 1)
        self.assertEqual(query.channels(self.con, {"tab": "tracking"})["total"], 1)
        self.assertEqual(query.channels(self.con, {"tab": "tracking", "min_minutes": "15"})["total"], 0)

    def test_manual_edits_survive_ai(self):
        self.channel()
        self.video(vid(1))
        niches.edit_manual(self.con, CID, {"niche": "Mi nicho"})
        self.con.commit()

        class Fake:
            class models:
                @staticmethod
                def generate_content(**kw):
                    return mock.Mock(text=json.dumps([{"id": CID, "niche": "Otro", "subniche": "Sub",
                                                       "is_faceless": "Sí", "content_style": "Documental",
                                                       "estimated_rpm_tier": "Alto"}]))
        self.assertEqual(ai.classify_pending(self.con, client=Fake, sleep=lambda s: None), 1)
        niches.classify_pending(self.con)
        row = self.con.execute("SELECT niche, subniche FROM channels").fetchone()
        self.assertEqual(tuple(row), ("Mi nicho", "Sub"))
        self.assertEqual(ai.pending_ids(self.con), [])

    def test_ai_batches_pause_and_backoff(self):
        for i in range(30):
            self.channel(f"UC{i}")
            self.video(vid(i), f"UC{i}")
        calls, sleeps = [], []

        class Fake:
            class models:
                @staticmethod
                def generate_content(**kw):
                    calls.append(1)
                    if len(calls) == 1:
                        raise Exception("429 RESOURCE_EXHAUSTED")
                    return mock.Mock(text="[]")
        ai.classify_pending(self.con, client=Fake, sleep=sleeps.append)
        self.assertEqual(len(calls), 3)
        self.assertEqual(sleeps, [ai.BACKOFF[0], ai.BATCH_PAUSE])

    def test_niche_ranking_and_video_list(self):
        for i in range(12):
            good = i < 6
            self.channel(f"UC{i}", niche="Bueno" if good else "Flojo", status="tracking" if good else "radar")
            self.video(vid(i), f"UC{i}", views=50_000 if good else 500)
        self.channel("UCsolo", niche="Raro")
        self.video(vid(99), "UCsolo", views=900_000)
        ranking = query.niche_ranking(self.con)["niches"]
        self.assertEqual([n["niche"] for n in ranking], ["Bueno", "Flojo", "Raro"])
        self.assertEqual((ranking[0]["success_pct"], ranking[1]["success_pct"]), (100, 0))
        self.assertGreater(ranking[0]["score"], ranking[1]["score"])
        self.assertIsNone(ranking[2]["score"])  # un solo canal no entra en el ranking
        out = query.videos(self.con, {"niche": "Bueno", "outliers": "1"}, page_size=4)
        self.assertEqual((out["total"], len(out["rows"])), (6, 4))
        self.assertEqual(out["rows"][0]["channel"]["niche"], "Bueno")
        self.assertEqual(query.videos(self.con, {"published_days": "1"})["total"], 0)
        self.assertEqual(query.overview(self.con)["week_outliers"], 7)

    def test_romantic_is_not_history(self):
        self.assertNotEqual(niches.base_niche("", [], "", ["Romantic love songs", "A romantic family"]), "Historia")
        self.assertEqual(niches.base_niche("", [], "", ["The Roman Empire", "Romans at war"]), "Historia")

    def test_niches_stay_general(self):
        # la frase de búsqueda ya no se convierte en nicho; lo que no se reconoce va a "Otros"
        self.assertEqual(niches.base_niche("understanding the housing market crash 2008 documentary", [], "", []),
                         "Finanzas y negocios")
        self.assertEqual(niches.base_niche("wealth inequality explained long essay", [], "", []), "Finanzas y negocios")
        self.assertEqual(niches.base_niche("freud vs jung detailed analysis", [], "", []), "Psicología y desarrollo")
        self.assertEqual(niches.base_niche("search for exoplanets detailed analysis", [], "", []), "Ciencia y espacio")
        self.assertEqual(niches.base_niche("zzz qqq", [], "", []), niches.OTHER)

    def test_normalize_old_names_and_facets(self):
        self.channel("UCa", niche="Understanding the housing market crash 2008 documentary", niche_source="local",
                     seed_keyword="understanding the housing market crash 2008 documentary")
        self.channel("UCb", niche="Entretenimiento y Drama", niche_source="ai", ai_classified_at=iso())
        self.channel("UCc", niche="Mi propio nicho", locked_fields='["niche"]')
        self.channel("UCd", niche="Historia", status="discarded", status_reason="shorts")  # Shorts sin vídeos
        for cid in ("UCa", "UCb", "UCc"):
            self.video("v" + cid, cid)
        self.assertEqual(niches.normalize(self.con), 2)
        names = {r[0]: r[1] for r in self.con.execute("SELECT id, niche FROM channels")}
        self.assertEqual(names["UCa"], "Finanzas y negocios")
        self.assertEqual(names["UCb"], niches.OTHER)
        self.assertEqual(names["UCc"], "Mi propio nicho")  # lo editado a mano se respeta
        self.assertIsNone(self.con.execute("SELECT ai_classified_at FROM channels WHERE id='UCb'").fetchone()[0])
        facets = query.facets(self.con)
        self.assertNotIn("Historia", facets["niches"])  # un nicho que solo tiene Shorts archivados no aparece
        self.assertEqual(facets["niche_counts"]["Finanzas y negocios"], 1)

    def test_rpm_estimate_age_and_views_filters(self):
        self.channel("UCfin", niche="Finanzas y negocios", created_at=ago(days=100))
        self.channel("UCkid", niche="Infantil", created_at=ago(days=10))
        self.channel("UCia", niche="Infantil", estimated_rpm_tier="Alto", created_at=ago(days=50))
        for cid in ("UCfin", "UCkid", "UCia"):
            self.video("v" + cid, cid, views=50_000)
        rows = {r["id"]: r for r in query.channels(self.con, {"tab": "radar"})["rows"]}
        self.assertEqual((rows["UCfin"]["rpm"]["tier"], rows["UCfin"]["rpm"]["source"]), ("Alto", "nicho"))
        self.assertEqual((rows["UCkid"]["rpm"]["tier"], rows["UCia"]["rpm"]["tier"]), ("Bajo", "Alto"))
        self.assertEqual(rows["UCia"]["rpm"]["source"], "ia")
        video = rows["UCfin"]["videos"][0]
        self.assertEqual((video["earn_low"], video["earn_high"]), (400.0, 1000.0))  # 50 mil visitas x 8-20 $/1000
        ids = lambda f: {r["id"] for r in query.channels(self.con, {"tab": "radar", **f})["rows"]}
        self.assertEqual(ids({"rpm": "Alto"}), {"UCfin", "UCia"})
        self.assertEqual(ids({"min_age_days": "30"}), {"UCfin", "UCia"})
        self.assertEqual(ids({"min_age_days": "30", "max_age_days": "70"}), {"UCia"})
        self.assertEqual(ids({"min_views": "50001"}), set())
        self.assertEqual(query.videos(self.con, {"sort": "earn"})["rows"][-1]["channel"]["id"], "UCkid")

    def test_ai_off_by_default(self):
        self.assertFalse(ai.enabled(self.con))

    def test_migration_runs_once_and_keeps_json(self):
        def old(seconds):
            return {"state": {}, "old_channels": ["UCx"], "channels": {CID: {
                "title": "Viejo", "created": ago(days=20), "subscribers": 10, "total_views": 1000, "video_count": 2,
                "niche": "ancient history", "last_measured": "2026-11-30 10:00", "history": [],
                "top_shorts": [{"id": vid(1), "title": "a", "seconds": seconds, "views": 50_000,
                                "published": ago(days=5)}]}}}
        d = tempfile.mkdtemp()
        path = os.path.join(d, "channels_long.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(old(900), f)
        before = open(path, "rb").read()
        self.assertEqual(migrate.run(self.con, d)["legacy_long"], {"channels": 1, "videos": 1})
        self.assertIsNone(migrate.run(self.con, d))
        self.assertEqual(self.status(), ("tracking", "opportunity"))
        self.assertEqual(open(path, "rb").read(), before)

    def test_web_guard_filters_and_tags(self):
        from radar.web import create_app
        self.channel()
        self.video(vid(1))
        client = create_app().test_client()
        self.assertEqual(client.post("/api/tags", json={"name": "x"}).status_code, 403)
        self.assertEqual(client.get("/api/state", headers={"Host": "evil.example"}).status_code, 403)
        h = {"X-Radar": "1"}
        client.post("/api/tags", json={"name": "Replicable"}, headers=h)
        tag = client.get("/api/state").get_json()["tags"][0]["id"]
        client.post("/api/channels/tags", json={"ids": [CID], "tag": tag}, headers=h)
        client.post("/api/channels/status", json={"ids": [CID], "status": "discarded"}, headers=h)
        rows = client.get(f"/api/channels?tab=discarded&tag={tag}&sort=title").get_json()["rows"]
        self.assertTrue(rows[0]["status_locked"])
        self.assertEqual(client.post("/api/rules", json={"outlier_min_views": "abc"}, headers=h).status_code, 400)
        self.assertEqual(client.post("/api/search", json={"keywords": []}, headers=h).status_code, 400)
        self.assertEqual(client.post("/api/classify", json={}, headers=h).status_code, 400)


if __name__ == "__main__":
    unittest.main()
