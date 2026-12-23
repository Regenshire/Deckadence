"""Private phone transport and inventory isolation. No real listener or camera."""
import unittest
from unittest.mock import patch
from flask import Flask
from werkzeug.test import Client

from ui import catalogue_scanner as reader
from ui.mobile_tls import BASE, only_phone
from ui.phone_scanner import IDLE, PIN_LIFE, register_phone


class PhoneTests(unittest.TestCase):
    pc = "http://127.0.0.1:5050"
    lan = "http://192.168.25.10:5050"
    peer = "192.168.25.11"

    def setUp(self):
        app=Flask(__name__)
        app.register_blueprint(reader.bp)
        register_phone(app,{"get_preferred_local_ip":lambda:"192.168.25.10",
                            "build_qr_code_png_bytes":lambda url:b"fake-qr"})
        self.client=app.test_client()
        self.hub=app.extensions["phone_scanner"]
        self.addCleanup(self.hub.clear)

    def call(self,path,body=None,key="",mobile=False,headers=None,ip=None,raw=None):
        site=self.lan if mobile else self.pc
        args={"base_url":site,"environ_overrides":{"REMOTE_ADDR":ip or (self.peer if mobile else "127.0.0.1")},
              "headers":{"Origin":site,"X-Scan-Key":key,**(headers or {})}}
        if raw is None:
            return self.client.post(BASE+"/"+path,json=body or {},**args)
        return self.client.post(BASE+"/"+path,data=raw,content_type="image/jpeg",**args)

    def pair(self):
        data=self.call("open").get_json()
        self.host=data["key"]
        join=self.call("join",{"code":data["code"]},mobile=True)
        self.assertEqual(join.status_code,200)
        self.key=join.get_json()["key"]
        self.call("poll",{"latest":{"paused":False}},self.host)
        return data

    def test_desktop_and_phone_roles(self):
        self.assertEqual(self.call("open",mobile=True).status_code,403)
        self.assertEqual(self.call("open",headers={"Origin":"http://other"}).status_code,403)
        self.assertEqual(self.call("open",ip="192.0.2.8").status_code,403)
        data=self.pair()
        self.assertEqual(self.call("join",{"code":data["code"]},mobile=True).status_code,409)
        self.assertEqual(self.call("state",key=self.key,mobile=True,ip="192.168.25.12").status_code,403)
        self.assertEqual(self.call("poll",key=self.key,mobile=True).status_code,403)
        self.assertEqual(self.call("close",key=self.key,mobile=True).status_code,403)
        self.assertEqual(self.call("open").status_code,409)
        self.assertEqual(self.call("state",key=self.key,mobile=True,headers={"Origin":"https://other"}).status_code,403)
        self.assertEqual(self.call("preview",key=self.key,mobile=True,raw=b"x").status_code,403)
        self.assertEqual(self.client.post(BASE[:-6]+"/identify",base_url=self.lan,
            headers={"X-Scan-Key":self.key,"Origin":self.lan},environ_overrides={"REMOTE_ADDR":self.peer}).status_code,403)
        self.assertEqual(self.call("close",key=self.host).status_code,204)
        self.assertEqual(self.call("state",key=self.key,mobile=True).status_code,410)

    def test_manual_cleanup_requires_local_confirmation_and_invalidates_queue(self):
        self.pair()
        link=self.hub.link
        link.preview=b"private preview"
        link.enqueue(dict(kind="card",jpeg=b"private capture"))
        endpoint=BASE.removesuffix("/phone")+"/cleanup"
        def clear(origin=self.pc, confirmation="clear-scanner-photos", address="127.0.0.1"):
            return self.client.post(endpoint, json={"confirm":confirmation}, base_url=self.pc,
                headers={"Origin":origin}, environ_overrides={"REMOTE_ADDR":address})
        self.assertEqual(clear(origin="https://other").status_code,403)
        self.assertEqual(clear(address=self.peer).status_code,403)
        self.assertEqual(clear(confirmation="").status_code,400)
        self.assertTrue(link.pending)
        self.assertTrue(link.preview)
        response=clear()
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.client.get(endpoint,base_url=self.pc).json,response.json)
        self.assertIsNone(link.preview)
        self.assertFalse(link.pending)
        self.assertIsNone(self.hub.link)
        self.assertEqual(self.call("state",key=self.key,mobile=True).status_code,410)
        self.assertEqual(clear().json["version"],response.json["version"]+1)

    def test_expiration_and_attempts(self):
        data=self.call("open").get_json()
        for i in range(8):
            self.assertEqual(self.call("join",{"code":"no"},mobile=True).status_code,403)
        self.assertEqual(self.call("join",{"code":data["code"]},mobile=True).status_code,429)
        self.hub.link.started-=PIN_LIFE+1
        self.assertEqual(self.call("join",{"code":data["code"]},mobile=True).status_code,410)
        self.pair()
        self.hub.link.host_seen-=IDLE+1
        self.assertEqual(self.call("state",key=self.key,mobile=True).status_code,410)

    def photo(self,index,auto=False,held=False):
        self.hub.link.last_attempt=0
        return self.call("capture",key=self.key,mobile=True,raw=b"camera-jpeg",headers={
            "X-Capture-ID":str(index)*32,"X-Auto":str(int(auto)),"X-Held":str(int(held))})

    def test_idempotent_delivery_and_control_order(self):
        self.pair()
        with (patch.object(reader,"decode"),patch.object(reader,"classify",return_value={
                "cards":[{"uid":"local","name":"Card"}],"status":"review"}) as model):
            self.assertEqual(self.photo(1,True).get_json()["seq"],1)
            self.assertEqual(self.photo(1,True).get_json()["seq"],1)
            model.assert_called_once()
            self.assertTrue(self.photo(2,True,True).get_json()["duplicate"])
            self.assertEqual(self.photo(3,True).get_json()["seq"],2)
            self.assertEqual(self.photo(4).get_json()["seq"],3)
        for number in (1,2,3):
            poll=self.call("poll",{"ack":number-1},self.host).get_json()
            self.assertEqual(poll["event"]["seq"],number)
            image=self.call("image",{"seq":number},self.host)
            self.assertEqual(image.data,b"camera-jpeg")
        self.assertIsNone(self.call("poll",{"ack":3,"latest":{"seq":3,"paused":False}},self.host).get_json()["event"])
        self.assertEqual(self.call("action",{"kind":"undo","seq":2},self.key,True).status_code,409)
        self.assertEqual(self.call("action",{"kind":"finish","seq":3,"finish":"fake"},self.key,True).status_code,400)
        self.assertEqual(self.call("action",{"kind":"undo","seq":3},self.key,True).status_code,204)
        self.assertEqual(self.call("action",{"kind":"undo","seq":3},self.key,True).status_code,409)

    def test_phone_replacement_uses_server_printings(self):
        self.pair()
        self.call("poll",{"latest":{"seq":1,"paused":False}},self.host)
        choice={"uid":"id1","name":"Card","code":"SET","no":"23","set":"Set"}
        action={"kind":"replace","seq":1,"uid":"id1","name":"Wrong"}
        self.assertEqual(self.call("action",action,self.key,True).status_code,400)
        with patch.object(reader,"printings",return_value=[choice]):
            self.assertEqual(self.call("search",{"seq":1,"q":"Card"},self.key,True).get_json(),[choice])
        self.assertEqual(self.call("action",action,self.key,True).status_code,204)
        self.assertEqual(self.call("poll",{},self.host).get_json()["event"]["card"],choice)

    def test_unidentified_and_paused(self):
        self.pair()
        with (patch.object(reader,"decode"),patch.object(reader,"classify",return_value={
                "cards":[],"status":"unresolved"})):
            self.assertIsNone(self.photo(1,True).get_json()["seq"])
            self.assertEqual(self.photo(2).get_json()["seq"],1)
            self.call("poll",{"latest":{"paused":True}},self.host)
            self.assertEqual(self.photo(3).status_code,409)
        self.assertEqual(self.call("leave",key=self.key,mobile=True).status_code,204)
        self.assertEqual(self.call("state",key=self.key,mobile=True).status_code,403)

    def test_tls_listener_is_not_general_catalogue_access(self):
        from werkzeug.wrappers import Response
        host="192.168.25.10:5051"
        client=Client(only_phone(Response("ok"),host))
        for path in ("/","/card-catalogue","/card-catalogue/change",BASE+"/open",
                     BASE+"/poll","/maintenance/lifecycle/health","/static/js/card_collection.js"):
            self.assertEqual(client.get(path,base_url="https://"+host).status_code,404)
        self.assertEqual(client.get(BASE,base_url="https://"+host).status_code,200)
        self.assertEqual(client.get(BASE,base_url="http://"+host).status_code,404)
        self.assertEqual(client.get(BASE,base_url="https://example.org").status_code,404)
