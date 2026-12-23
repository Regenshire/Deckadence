"""Live scanner contracts. No physical webcam, downloaded models, or real inventory."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

import cv2 as cv
import numpy as np
from flask import Flask
from PIL import Image

from scanner import live, marks, reader_runtime, treatment, vision, visual
from ui.catalogue_scanner import bp


def jpg(image):
    return cv.imencode(".jpg", image)[1].tobytes()


class ReaderRuntimeTests(unittest.TestCase):
    def test_source_environment_must_share_executable(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory).resolve()
            env=root/".venv"
            site=env/("Lib/site-packages" if sys.platform=="win32" else
                      f"lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages")
            site.mkdir(parents=True)
            cfg=env/"pyvenv.cfg"
            with patch.object(reader_runtime,"__file__",str(root/"scanner"/"reader_runtime.py")):
                self.assertIsNone(reader_runtime._matching_site())
                cfg.write_text(f"executable = {cfg}\n",encoding="utf-8")
                self.assertIsNone(reader_runtime._matching_site())
                cfg.write_text(f"executable = {sys.executable}\n",encoding="utf-8")
                self.assertEqual(reader_runtime._matching_site(),site)
                with patch.object(sys,"frozen",True,create=True):
                    self.assertIsNone(reader_runtime._matching_site())

    def test_failed_source_import_restores_normal_imports(self):
        reader_runtime.ensure_reader.cache_clear()
        self.addCleanup(reader_runtime.ensure_reader.cache_clear)
        original=list(sys.meta_path)
        def fail(name):
            finder=sys.meta_path[-1]
            self.assertIsInstance(finder,reader_runtime._ReaderPackages)
            self.assertIsNone(finder.find_spec("numpy"))
            self.assertIsNone(finder.find_spec("cv2"))
            self.assertIsNone(finder.find_spec("onnxruntime",["parent"]))
            raise ImportError(name)
        with (patch.object(reader_runtime,"find_spec",return_value=None),
              patch.object(reader_runtime,"_matching_site",return_value=Path.cwd()),
              patch.object(reader_runtime,"import_module",side_effect=fail)):
            with self.assertRaises(ImportError):
                reader_runtime.ensure_reader()
        self.assertEqual(sys.meta_path,original)


class CameraApiTests(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__,static_folder=str(Path(__file__).resolve().parents[1]/"static"))
        self.app = app
        app.register_blueprint(bp)
        self.client = app.test_client()
        self.prefix = "/card-catalogue/scanner"
        self.headers = {"Origin": "http://localhost", "X-Scan":str(uuid4()), "X-Time":"1"}
        self.addCleanup(live.end, self.headers["X-Scan"])
        self.empty = np.full((800, 568, 3), 75, np.uint8)

    def post(self, operation, payload=b"", **extra):
        headers = {**self.headers, **extra}
        return self.client.post(self.prefix+operation, headers=headers, data=payload, content_type="image/jpeg")

    def test_missing_reader_reports_service_unavailable(self):
        with patch.object(live,"prepare",side_effect=ImportError):
            self.assertEqual(self.post("/prepare").status_code,503)
        with patch.object(live,"identify",side_effect=ImportError):
            self.assertEqual(self.post("/identify",jpg(self.empty)).status_code,503)

    def test_loopback_and_origin_required(self):
        self.assertEqual(self.post("/identify", Origin="http://other").status_code, 403)
        self.assertEqual(self.post("/end", Origin="").status_code, 403)
        denied = self.client.post(self.prefix+"/frame", headers=self.headers,
                                  environ_overrides={"REMOTE_ADDR":"192.0.2.1"})
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(self.post("/frame", b"no image").status_code, 400)
        self.assertEqual(self.post("/frame", **{"X-Time":"nan"}).status_code, 400)
        self.assertEqual(self.post("/identify", jpg(np.zeros((20,20,3),np.uint8))).status_code, 400)

    def test_capture_preserves_printing_outside_inner_frame(self):
        scene = np.full((1160, 830, 3), 12, np.uint8)
        inner = np.float32([[115, 158], [715, 158], [715, 990], [115, 990]])
        np.testing.assert_array_equal(live._include_printed_edges(scene, inner), inner)
        cv.putText(scene, "R 0123", (135, 1018), cv.FONT_HERSHEY_SIMPLEX,
                   .84, (236, 236, 236), 2)
        for image in (scene, scene[::-1, ::-1]):
            expanded = live._include_printed_edges(image, inner)
            self.assertGreater(expanded[2, 1], 1020)
        tight = np.float32([[1, 1], [828, 1], [828, 1158], [1, 1158]])
        np.testing.assert_array_equal(live._include_printed_edges(scene, tight), tight)

    def test_corner_loss_needs_artwork_before_hands_free_capture(self):
        detector = live.MatDetector()
        detector.calibrate(self.empty)
        scene = self.empty.copy()
        # Four clipped corners leave less than 89% of the enclosing rectangle.
        polygon = np.int32([[210,129],[358,129],[478,249],[478,551],
                            [358,671],[210,671],[90,551],[90,249]])
        cv.fillConvexPoly(scene,polygon,(159,196,205))
        cv.putText(scene,"Scanner",(155,310),cv.FONT_HERSHEY_SIMPLEX,1,(0,0,0),2)
        with patch.object(detector, "art_present",return_value=False) as check:
            self.assertIsNone(detector.fit_to_mat(scene))
            check.assert_called_once()
        with patch.object(detector, "art_present",return_value=True):
            with patch.object(live,"_quality",return_value=1):
                self.assertEqual(detector.fit_to_mat(scene).state,"card")

    def test_manual_assistance_preserves_details_and_held_lock(self):
        def frame(step):
            return self.post("/frame", jpg(self.empty), **{"X-Step":step})
        self.assertEqual(frame("feed").status_code, 409)
        self.assertEqual(frame("set").json["state"], "ready")
        result = frame("guide")
        self.assertEqual(result.mimetype, "image/jpeg")
        self.assertEqual(result.headers["Cache-Control"], "no-store")
        self.assertEqual(live.decode(result.data).shape, self.empty.shape)
        self.assertEqual(frame("guide").json["state"], "held")
        self.assertEqual(self.post("/end").status_code, 204)
        self.assertEqual(frame("feed").status_code, 409)

    def test_gallery_cache_miss_never_redirects_a_scan(self):
        from flask import redirect
        self.app.view_functions["chaos_card_image_preview"] = lambda card_uuid: redirect("https://example.org/")
        self.app.view_functions["card_library_search"] = lambda: dict(results=[
            dict(card_uuid="abc",image_src="https://example.org/")])
        item = self.client.get(self.prefix+"/library").json["results"][0]
        self.assertEqual(item["image_src"],self.prefix+"/thumbnail/abc")
        with self.client.get(item["image_src"]) as reply:
            self.assertEqual(reply.status_code,200)
            self.assertEqual(reply.mimetype,"image/svg+xml")
            self.assertNotIn("Location",reply.headers)

    def test_unknown_card_no_write(self):
        result = dict(status="unresolved", candidates=[])
        with patch.object(live,"identify",return_value=result):
            response = self.post("/identify",jpg(self.empty))
        self.assertEqual(response.json,dict(status="unresolved",cards=[],finish=None,evidence=None,regions=None,rotation=0))


class PrintingMarkTests(unittest.TestCase):
    def setUp(self):
        self.base = dict(card_uuid="base",set_code="ABC",collector_number="21")
        self.promo = dict(card_uuid="promo",set_code="PABC",collector_number="21p")
        self.other = dict(card_uuid="other",set_code="PXYZ",collector_number="21p")
        self.reprint = dict(card_uuid="list",set_code="PLST",collector_number="ABC-21")
        self.labels = {"base":"ordinary","promo":"planeswalkerstamped",
                       "other":"planeswalkerstamped","list":"list"}
        self.items = [self.base,self.other,self.reprint,self.promo]
        self.image = np.zeros((936,672,3),np.uint8)

    def test_reorder_only_within_the_chosen_printing_family(self):
        for label,first in [("planeswalkerstamped",self.promo),("list",self.reprint)]:
            layout = {}
            with patch.object(marks,"detect",return_value=label):
                items = marks.prioritize(self.items,self.labels,self.image,.075,object(),layout)
            self.assertEqual(items[0],first)
            self.assertCountEqual(items,self.items)
            self.assertEqual(layout["mark"],label)
            self.assertIn("mark",live.review_regions(np.float32([[0,0],[1,0],[1,1],[0,1]]),
                                                    dict(layout=layout)))

    def test_no_inference_from_absence_or_inconsistent_marks(self):
        with patch.object(marks,"scores",return_value=np.array([[.01,.99,0,0],[.77,.23,0,0]])):
            self.assertIsNone(marks.detect(self.image,.075,object()))
        with patch.object(marks,"scores",return_value=np.array([[1.,0,0,0],[1.,0,0,0]])):
            self.assertIsNone(marks.detect(self.image,.075,object()))
        with patch.object(marks,"detect",return_value="datestamped"):
            self.assertIs(marks.prioritize(self.items,self.labels,self.image,.075,object(),{}),self.items)
        self.assertIs(marks.prioritize(self.items,self.labels,self.image,.075,None,{}),self.items)

    def test_date_stamped_and_list_numbers_remain_distinct(self):
        self.assertEqual(marks.family("PABC","1S","datestamped"),("ABC","1"))
        self.assertEqual(marks.family("PABC","1p","planeswalkerstamped"),("ABC","1"))
        self.assertEqual(marks.family("PLST","ABC-1","list"),("ABC","1"))
        self.assertEqual(marks.family("ABC","1s","ordinary"),("ABC","1s"))
        self.assertEqual(marks.patches(Image.fromarray(self.image)).shape,(64,64,9))


class FrameTreatmentTests(unittest.TestCase):
    def setUp(self):
        self.ext = dict(card_uuid="ext",set_code="ABX",collector_number="350")
        self.base = dict(card_uuid="ordinary",set_code="ABX",collector_number="70")
        self.options = [self.ext,self.base]
        self.labels = {"ext":("ABX","art",True),"ordinary":("ABX","art",False)}
        self.photo = np.zeros((500,360,3),np.uint8)

    def test_same_art_and_close_scores_may_change_first_suggestion(self):
        clues={("ABX","350"):(.85,),("ABX","70"):(.83,)}
        with patch.object(treatment,"classify",return_value="regular"):
            ordered=treatment.prefer(self.options,self.labels,clues,self.photo,.075,{},object())
        self.assertEqual(ordered,[self.base,self.ext])
        self.assertEqual(self.options,[self.ext,self.base])

    def test_never_promote_against_strong_digits_or_different_art(self):
        with patch.object(treatment,"classify") as classify:
            clues={("ABX","350"):(.85,),("ABX","70"):(.55,)}
            for variants,values in [(self.labels,clues),
                                    (dict(self.labels,ordinary=("ABX","other",False)),{}),
                                    (dict(self.labels,ordinary=("BBB","art",False)),{})]:
                self.assertIs(treatment.prefer(self.options,variants,values,self.photo,.075,{},object()),
                              self.options)
            classify.assert_not_called()

    def test_inconclusive_frame_leaves_candidates_intact(self):
        for scores in [np.array([[.99,.01],[.03,.97]]),np.array([[.9,.1],[.9,.1]])]:
            with patch.object(treatment,"scores",return_value=scores):
                self.assertIs(treatment.prefer(self.options,self.labels,{},self.photo,.075,{},object()),
                              self.options)


class VisualReviewTests(unittest.TestCase):
    def setUp(self):
        self.photo = np.zeros((936,672,3), np.uint8)
        self.index = Mock()
        self.index._cards = []
        self.a = dict(card_uuid="one",name="Island",conflicts=[],matches=["name"])
        self.b = dict(self.a,card_uuid="two")
        self.index.lookup.return_value = dict(candidates=[self.a,self.b])
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.review = vision.VisionReader(SimpleNamespace(index=self.index),Path(self.tmp.name)/"absent.npz")
        self.original = dict(status="unresolved", candidates=[], finish={"finish":"nonfoil"})

    def test_shared_art_preserves_uncached_alternative_and_unknown_finish(self):
        self.review.rank = Mock(return_value=([],{"Island":(.91,"one",False)}))
        result = self.review.review(self.photo, self.original)
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["evidence"], "art")
        self.assertIsNone(result["finish"])
        self.assertEqual(result["candidates"],[self.a,self.b])

    def test_uncertain_art_and_random_number_are_not_a_name(self):
        self.review.rank = Mock(return_value=([],{"Island":(.91,"one",False),"Swamp":(.89,"other",False)}))
        original = dict(self.original,status="review",candidates=[dict(self.a,matches=["number"],uncertain=[])])
        self.assertEqual(self.review.review(self.photo,original)["candidates"],[])

    def test_no_transcribed_characters_or_cached_art_required(self):
        self.review.rank = Mock(return_value=([((.78,0,.74,0,0,.08,False),"Island")],{}))
        result = self.review.review(self.photo,self.original)
        self.assertEqual(result["evidence"],"title")
        self.assertEqual(result["status"],"review")
        self.assertEqual(result["candidates"][0]["name"],"Island")

    def test_strict_results_do_not_get_replaced(self):
        for status in ("matched","provisional"):
            strict = dict(self.original,status=status)
            self.assertIs(self.review.review(self.photo,strict),strict)

    def test_matching_artwork_ignores_uniform_and_undersized_photos(self):
        encoder = Mock()
        encoder.encode.return_value = np.tile(np.eye(1,128,dtype=np.float32),(8,1))
        self.assertIsNone(visual.Encoder.appearance(encoder,self.photo))
        self.assertIsNone(visual.Encoder.appearance(encoder,self.photo[:40]))
        encoder.encode.assert_not_called()
        photo = self.photo.copy()
        photo[150:350,130:440] = (255,155,150)
        vectors = visual.Encoder.appearance(encoder,photo)
        self.assertEqual(len(vectors),8)
        self.assertEqual(vectors[0][0],127)
        self.assertEqual(vectors[-1][0],0)

    def test_encoder_reads_only_explicit_model_version(self):
        path = Path(self.tmp.name)/"invalid.npz"
        np.savez(path,version=0)
        with self.assertRaises(ValueError):
            visual.Encoder(path)

    def test_manual_guide_straightens_a_rotated_card_without_clipping(self):
        frame = np.full((950,720,3),17,np.uint8)
        points = cv.boxPoints(((365,490), (420,585), 5))
        cv.fillConvexPoly(frame,np.int32(points), (140,150,180))
        cropped = live._card_in_guide(frame)
        self.assertIsNotNone(cropped)
        self.assertAlmostEqual(cropped.shape[0],585,delta=8)
        self.assertAlmostEqual(cropped.shape[1],420,delta=8)
        self.assertIsNone(live._card_in_guide(self.photo))

    def test_small_centered_card_on_wide_camera(self):
        frame = np.full((1380,990,3),16,np.uint8)
        points = cv.boxPoints(((492,673), (324,451), 4.5))
        cv.fillConvexPoly(frame,np.int32(points),(172,145,131))
        outline = np.zeros((4,2),np.float32)
        corrected = live._card_in_guide(frame,outline)
        self.assertIsNotNone(corrected)
        self.assertAlmostEqual(corrected.shape[0],451,delta=8)
        self.assertAlmostEqual(corrected.shape[1],324,delta=8)
        np.testing.assert_allclose(outline.mean(axis=0), (.497,.488), atol=.008)

    def test_small_rectangles_outside_center_or_multiple_are_ignored(self):
        for boxes in (
                [(370,660,620,990)],
                [(40,437,360,884)],
                [(270,535,719,855)],
                [(127,463,446,907),(543,463,862,907)]):
            with self.subTest(boxes=boxes):
                frame = np.full((1380,990,3),16,np.uint8)
                for x,y,r,b in boxes:
                    cv.rectangle(frame,(x,y),(r,b),(139,159,181),-1)
                self.assertIsNone(live._card_in_guide(frame))

    def test_tilted_card_with_one_corner_just_outside_guide(self):
        frame = np.full((1110,790,3),10,np.uint8)
        points = cv.boxPoints(((381,553), (648,904), 8.5))
        self.assertLess(points[:,0].min(),0)
        cv.fillConvexPoly(frame,np.int32(points),(105,175,216))
        corrected = live._card_in_guide(frame)
        self.assertIsNotNone(corrected)
        self.assertAlmostEqual(corrected.shape[0],904,delta=10)
        self.assertIsNone(live._card_in_guide(frame[:,80:]))

    def test_retry_after_a_tied_title_fragment(self):
        box = np.float32([[20,26],[211,26],[211,53],[20,53]])
        self.review.reader.lines = Mock(return_value=[])
        self.review._shortlist = Mock(side_effect=[
            [(.75,"Island"),(.74,"Swamp")], [(1.0,"Plains")]])
        with patch.object(vision,"_lines",side_effect=[[(0,box)],[(0,box)]]), \
                patch.object(vision,"_letter_shape",side_effect=[.59,.58,.89]):
            ranked, _ = self.review.rank(self.photo)
        self.assertEqual(ranked[0][1],"Plains")
        self.assertEqual(self.review.reader.lines.call_count,2)

    def test_two_regions_do_not_choose_an_arbitrary_card(self):
        frame = np.full((960,720,3), 21, np.uint8)
        frame[60:460,10:300] = 137
        frame[490:890,350:640] = 144
        self.assertIsNone(live._card_in_guide(frame))

    def test_printing_comparison_reaches_beyond_first_twenty(self):
        self.review.rank = Mock(return_value=([((.78,0,.74,0,0,.08,False),"Island")],{}))
        self.review.database = Path(self.tmp.name)/"cards.db"
        self.review.printings["Island"] = [SimpleNamespace(uuid=f"card_{i}",code="XY",number=str(i),layout="normal")
                                          for i in range(30)]
        with patch.object(vision,"rank_printings",side_effect=lambda p,d,items,*a:items[::-1]):
            checked = self.review.review(self.photo,self.original)
        self.assertEqual(checked["candidates"][0]["card_uuid"],"card_29")
        self.assertEqual(len(checked["candidates"]),32)
        self.assertEqual(checked["status"],"review")

    def test_inspection_zones_follow_the_original_capture(self):
        outline = np.float32([[.1, .1],[.9,.1],[.9,.9],[.1,.9]])
        result = dict(rotation=180,layout=dict(title=.075,footer=(.065,.95)))
        zones = live.review_regions(outline,result)
        self.assertAlmostEqual(zones["title"][1],.16)
        self.assertAlmostEqual(zones["footer"][1],.86)
        self.assertAlmostEqual(zones["symbol"][0],.8)
        self.assertLess(zones["footer"][0],.3)
        result["candidates"] = [dict(layout="class")]
        self.assertGreater(live.review_regions(outline,result)["symbol"][1],.8)

    def test_art_contradiction_sends_exact_read_to_review(self):
        self.review.model = Mock()
        self.review._art = Mock(return_value={"Swamp":(.96, "other", False)})
        result = self.review.review(self.photo,dict(status="matched",candidates=[self.a]))
        self.assertEqual(result["status"],"review")

    def test_title_box_zoom_uses_native_pixels(self):
        line = vision._zoom(self.photo,np.float32([[50,130],[460,136],[460,172],[50,166]]))
        self.assertGreater(line.shape[1],410)
        views = list(vision._views(line))
        self.assertEqual(views[2].shape[0],2*line.shape[0])

