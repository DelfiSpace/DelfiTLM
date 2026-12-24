"""Test views html templates"""

from django.test import Client, TestCase, RequestFactory, tag
from django.contrib.messages.storage.fallback import FallbackStorage

from transmission.models import Downlink, Satellite, Uplink
from transmission.processing.satellites import SATELLITES
from transmission.processing.save_raw_data import process_uplink_and_downlink, store_frames
from transmission.views import delete_processed_frames

from members.models import Member

from unittest.mock import patch
# pylint: disable=all


class TestFrameSubmission(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.client = Client()
        self.user = Member.objects.create_superuser(username='user', email='user@email.com')
        self.user.set_password('delfispace4242')

        self.user.save()
        Satellite.objects.create(sat='delfipq', norad_id=1).save()

    def testSubmitFramesBatch(self):
        # add 3 valid frames from delfi_pq
        f1 = { "qos": 98.6, "sat": "delfipq", "timestamp": "2021-12-19T02:20:14.959630Z", "frequency": 2455.66,
              "frame": "8EA49EAA9C88E088988C92A0A26103F00008730150020002008100400000002D63007DE95A02FF64FFF1FFFF000F0BC3004411B00F990F8A000E03ECFFB3FFC300000000000000240000000000000EB80014FFFF0021000010CD0FE111560EECFF7CFEE0FF65FF0F00080000001000000FA20146104D012C00100000000500000B0001460B3B"}
        f2 = { "qos": 98.6, "sat": "delfipq", "timestamp": "2021-12-19T02:20:14.959630Z", "frequency": 2455.66,
              "frame": "8EA49EAA9C88E088988C92A0A26103F000081B015002000300000000000000000000000000000000000000000000"}
        f3 = { "qos": 98.6, "sat": "delfipq", "timestamp": "2021-12-19T02:20:14.959630Z", "frequency": 2455.66,
              "frame": "8EA49EAA9C88E088988C92A0A26103F000082801500200040093000E00000000AB0078993702FFEDFC10250027FFDDFF8D011A000000000000FFB4"}
        frame_list = [f1, f2, f3]

        for f in frame_list:
            f["link"] = "downlink"
        store_frames(frame_list, "user")
        self.assertEqual(len(Downlink.objects.all()), 3)

        for f in frame_list:
            f["link"] = "uplink"
        store_frames(frame_list, "user")
        self.assertEqual(len(Uplink.objects.all()), 3)

    def testSubmitFrameOneByOne(self):
        # add 3 valid frames from delfi_pq
        f1 = { "qos": 98.6, "sat": "delfipq", "timestamp": "2021-12-19T02:20:14.959630Z", "frequency": 2455.66,
              "frame": "8EA49EAA9C88E088988C92A0A26103F00008730150020002008100400000002D63007DE95A02FF64FFF1FFFF000F0BC3004411B00F990F8A000E03ECFFB3FFC300000000000000240000000000000EB80014FFFF0021000010CD0FE111560EECFF7CFEE0FF65FF0F00080000001000000FA20146104D012C00100000000500000B0001460B3B"}
        f2 = { "qos": 98.6, "sat": "delfipq", "timestamp": "2021-12-19T02:20:14.959630Z", "frequency": 2455.66,
              "frame": "8EA49EAA9C88E088988C92A0A26103F000081B015002000300000000000000000000000000000000000000000000"}
        f3 = { "qos": 98.6, "sat": "delfipq", "timestamp": "2021-12-19T02:20:14.959630Z", "frequency": 2455.66,
              "frame": "8EA49EAA9C88E088988C92A0A26103F000082801500200040093000E00000000AB0078993702FFEDFC10250027FFDDFF8D011A000000000000FFB4"}
        frame_list = [f1, f2, f3]

        for f in frame_list:
            f["link"] = "uplink"
            store_frames(f, "user")

        self.assertEqual(len(Uplink.objects.all()), 3)

class TestFramesProcessing(TestCase):
    def setUp(self):
        # processing creates SatParsers(), which needs the Java XTCE server and the XTCE files;
        # these tests mock the frame validation, so a fake parser set is enough
        patcher = patch('transmission.processing.save_raw_data.SatParsers')
        patcher.start()
        self.addCleanup(patcher.stop)

        self.factory = RequestFactory()
        self.client = Client()
        self.user = Member.objects.create_superuser(username='user', email='user@email.com')
        self.user.set_password('delfispace4242')

        self.user.save()
        Satellite.objects.create(sat='delfipq', norad_id=1).save()

        # add 3 valid frames from delfi_pq
        f1 = { "qos": 98.6, "sat": "delfipq", "timestamp": "2021-12-19T02:20:14.959630Z", "frequency": 2455.66,
              "frame": "8EA49EAA9C88E088988C92A0A26103F00008730150020002008100400000002D63007DE95A02FF64FFF1FFFF000F0BC3004411B00F990F8A000E03ECFFB3FFC300000000000000240000000000000EB80014FFFF0021000010CD0FE111560EECFF7CFEE0FF65FF0F00080000001000000FA20146104D012C00100000000500000B0001460B3B"}
        f2 = { "qos": 98.6, "sat": "delfipq", "timestamp": "2021-12-19T02:20:14.959630Z", "frequency": 2455.66,
              "frame": "8EA49EAA9C88E088988C92A0A26103F000081B015002000300000000000000000000000000000000000000000000"}
        f3 = { "qos": 98.6, "sat": "delfipq", "timestamp": "2021-12-19T02:20:14.959630Z", "frequency": 2455.66,
              "frame": "8EA49EAA9C88E088988C92A0A26103F000082801500200040093000E00000000AB0078993702FFEDFC10250027FFDDFF8D011A000000000000FFB4"}

        for f in [f1, f2, f3]:
            f["link"] = "downlink"
            store_frames(f, "user")
            f["link"] = "uplink"
            store_frames(f, "user")

    def tearDown(self):
        self.client.logout()


    @patch('transmission.processing.save_raw_data.store_frame_to_influxdb')
    def test_bad_request(self, mock_store_frame_to_influxdb):
        mock_store_frame_to_influxdb.return_value = (True, 'delfi_pq')

        self.assertEqual(len(Downlink.objects.all()), 3)
        self.assertEqual(len(Uplink.objects.all()), 3)
        # process frames
        process_uplink_and_downlink()

        self.assertEqual(len(Downlink.objects.all()), 3)
        self.assertEqual(len(Uplink.objects.all()), 3)
        # request to delete processed frames
        request = self.factory.get(path='transmission/delete-processed-frames/', content_type='application/json')
        setattr(request, 'session', 'session')
        setattr(request, '_messages', FallbackStorage(request))
        request.user = self.user

        # bad request
        res = delete_processed_frames(request, "uplink")
        self.assertEqual(res.status_code, 400)

        self.assertEqual(len(Downlink.objects.all()), 3)
        self.assertEqual(len(Uplink.objects.all()), 3)


    @patch('transmission.processing.save_raw_data.store_frame_to_influxdb')
    def test_delete_processed_frames(self, mock_store_frame_to_influxdb):
        mock_store_frame_to_influxdb.return_value = (True, 'delfi_pq')

        self.assertEqual(len(Downlink.objects.all()), 3)
        self.assertEqual(len(Uplink.objects.all()), 3)
        # process frames
        process_uplink_and_downlink()

        self.assertEqual(len(Downlink.objects.all()), 3)
        self.assertEqual(len(Uplink.objects.all()), 3)
        # request to delete processed frames
        request = self.factory.post(path='transmission/delete-processed-frames/', content_type='application/json')
        setattr(request, 'session', 'session')
        setattr(request, '_messages', FallbackStorage(request))
        request.user = self.user

        # invalid link
        res = delete_processed_frames(request, "foo")
        self.assertEqual(res.status_code, 400)

        self.assertEqual(len(Downlink.objects.all()), 3)
        self.assertEqual(len(Uplink.objects.all()), 3)

        res = delete_processed_frames(request, "uplink")
        self.assertEqual(res.status_code, 302)

        self.assertEqual(len(Downlink.objects.all()), 3)
        self.assertEqual(len(Uplink.objects.all()), 0)

        res = delete_processed_frames(request, "downlink")

        # frames were successfully removed
        self.assertEqual(len(Downlink.objects.all()), 0)
        self.assertEqual(len(Uplink.objects.all()), 0)
        self.assertEqual(res.status_code, 302)


    @patch('transmission.processing.save_raw_data.store_frame_to_influxdb')
    def test_delete_no_processed_frames(self, mock_store_frame_to_influxdb):
        mock_store_frame_to_influxdb.return_value = (False, None)

        self.assertEqual(len(Downlink.objects.all()), 3)
        self.assertEqual(len(Uplink.objects.all()), 3)

        process_uplink_and_downlink()

        # rejected frames are kept but marked processed and invalid
        self.assertEqual(len(Downlink.objects.filter(processed=True, invalid=True)), 3)
        self.assertEqual(len(Uplink.objects.filter(processed=True, invalid=True)), 3)

        request = self.factory.post(path='transmission/delete-processed-frames/', content_type='application/json')
        setattr(request, 'session', 'session')
        setattr(request, '_messages', FallbackStorage(request))
        request.user = self.user

        delete_processed_frames(request, "uplink")
        delete_processed_frames(request, "downlink")

        # processed frames, including invalid ones, are removed
        self.assertEqual(len(Downlink.objects.all()), 0)
        self.assertEqual(len(Uplink.objects.all()), 0)


    @patch('transmission.processing.save_raw_data.store_frame_to_influxdb')
    def test_duplicate_frames_are_not_invalid(self, mock_store_frame_to_influxdb):
        # recognised by a parser (satellite known) but already in influxdb, so not stored again
        mock_store_frame_to_influxdb.return_value = (False, 'delfi_pq')

        process_uplink_and_downlink()

        # duplicates are processed, but not marked invalid
        self.assertEqual(len(Downlink.objects.filter(processed=True, invalid=False)), 3)
        self.assertEqual(len(Uplink.objects.filter(processed=True, invalid=False)), 3)

    @patch('transmission.processing.save_raw_data.time.sleep')
    @patch('transmission.processing.save_raw_data.store_frame_to_influxdb')
    def test_reprocessing_retries_each_invalid_frame_once(self, mock_store_frame_to_influxdb, _):
        Downlink.objects.update(processed=True, invalid=True)
        Uplink.objects.update(processed=True, invalid=True)
        mock_store_frame_to_influxdb.return_value = (False, None)

        process_uplink_and_downlink(invalid_frames=True)

        # 3 downlink + 3 uplink frames, each tried exactly once, and still invalid
        self.assertEqual(mock_store_frame_to_influxdb.call_count, 6)
        self.assertEqual(len(Downlink.objects.filter(processed=True, invalid=True)), 3)
        self.assertEqual(len(Uplink.objects.filter(processed=True, invalid=True)), 3)

    @patch('transmission.processing.save_raw_data.time.sleep')
    @patch('transmission.processing.save_raw_data.store_frame_to_influxdb')
    def test_reprocessing_makes_decodable_frames_valid(self, mock_store_frame_to_influxdb, _):
        Downlink.objects.update(processed=True, invalid=True)
        Uplink.objects.update(processed=True, invalid=True)
        mock_store_frame_to_influxdb.return_value = (True, 'delfi_pq')

        process_uplink_and_downlink(invalid_frames=True)

        self.assertEqual(len(Downlink.objects.filter(processed=True, invalid=False)), 3)
        self.assertEqual(len(Uplink.objects.filter(processed=True, invalid=False)), 3)

    @patch('transmission.processing.save_raw_data.store_frame_to_influxdb')
    def test_delete_processed_frames_without_permissions(self, mock_store_frame_to_influxdb):
        unauthorized_user = Member.objects.create_user(username='unauthorized_user', email='unauthorized_user@email.com')
        unauthorized_user.set_password('delfispace4242')
        unauthorized_user.save()

        mock_store_frame_to_influxdb.return_value = (True, 'delfi_pq')
        self.assertEqual(len(Downlink.objects.all()), 3)
        self.assertEqual(len(Uplink.objects.all()), 3)

        process_uplink_and_downlink()

        self.assertEqual(len(Downlink.objects.all()), 3)
        self.assertEqual(len(Uplink.objects.all()), 3)

        # try to delete frames without proper rights
        request = self.factory.post(path='transmission/delete-processed-frames/', content_type='application/json')
        setattr(request, 'session', 'session')
        setattr(request, '_messages', FallbackStorage(request))
        request.user = unauthorized_user
        delete_processed_frames(request, "uplink")
        delete_processed_frames(request, "downlink")

        # no frames are removed
        self.assertEqual(len(Downlink.objects.all()), 3)
        self.assertEqual(len(Uplink.objects.all()), 3)

