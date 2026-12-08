import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import driver_status as driver
from preflight import Check, prepare_usb

class DriverTests(unittest.TestCase):
    def test_inf_ids_guid_and_utf16_strings(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'oem1.inf'
            text='AddService=WinUSB,0x00000002,Install\nDeviceID="VID_0E8D&PID_201C"\nD=Install,USB\\%DeviceID%\n'
            path.write_text(text,encoding='utf-16')
            self.assertEqual(driver.staged_modes(directory),set())
            path.write_text(text+driver.ANDROID_GUID,encoding='utf-16')
            self.assertEqual(driver.staged_modes(directory),{'0E8D:201C'})
            path.write_text(text.replace('VID_0E8D&PID_201C','VID_0E8D&PID_201C&MI_00')+driver.ANDROID_GUID,encoding='utf-16')
            self.assertEqual(driver.staged_modes(directory),set())
    def test_unbound_connected_device_is_not_ready_even_if_staged(self):
        for service in ('usbser', None):
            with self.subTest(service=service):
                rows=[{'id':'USB\\VID_0E8D&PID_2000\\TEST','service':service,'status':'OK','guids':[]}]
                with patch.dict('os.environ',{'WINDIR':'WINDOWS'}),patch.object(driver,'staged_modes',return_value=set(driver.MODES)),patch.object(driver.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(rows))):
                    states=driver.inspect_drivers()
                self.assertFalse(states['0E8D:2000']['ok'])
                self.assertTrue(states['0E8D:0003']['ok'])
    def test_query_error_does_not_report_success(self):
        with patch.dict('os.environ',{'WINDIR':'WINDOWS'}),patch.object(driver,'staged_modes',return_value=set(driver.MODES)),patch.object(driver.subprocess,'run',return_value=SimpleNamespace(returncode=1,stdout='')):
            with self.assertRaises(RuntimeError):driver.inspect_drivers()

    def test_workflow_prepares_only_missing_driver_modes(self):
        checks=[Check('USB 0E8D:2000', False, ''),
                Check('USB 0E8D:201C', True, ''),
                Check('USB 18D1:4EE0', False, '')]
        messages=[]
        with patch('preflight.subprocess.Popen') as start:
            process=start.return_value.__enter__.return_value
            process.stdout=['DRIVER_READY\n']
            process.wait.return_value=0
            self.assertTrue(prepare_usb(checks,'TARGET',messages.append))
            command=start.call_args.args[0]
            self.assertEqual(command[-4:],['-DeviceSerial','TARGET','-ModeList','0E8D:2000,18D1:4EE0'])
            self.assertEqual(messages[-1],'DRIVER_READY')
            process.wait.return_value=1
            with self.assertRaises(RuntimeError):
                prepare_usb(checks,'TARGET',messages.append)
            start.reset_mock()
            self.assertFalse(prepare_usb([checks[1]],'TARGET',messages.append))
            start.assert_not_called()

if __name__=='__main__':unittest.main()
