"""Profile reuse and explicit duplicate cleanup; never access real Wi-Fi in tests."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
for base in (ROOT,ROOT/'mang_chung',ROOT/'1_bat_tool'):
    sys.path.insert(0,str(base))
import ctypes,hashlib,json,tempfile,unittest
from unittest.mock import Mock
import xml.etree.ElementTree as ET
from tools import windows_wifi as w

NS={'w':w.WLAN_NAMESPACE}

def xml(name,ssid='TECNO',mode='auto',encrypted=True,auth='WPA2PSK'):
    _,text=w.create_profile_xml(ssid,'FixturePassword1',name)
    tree=ET.fromstring(text)
    tree.find('w:connectionMode',NS).text=mode
    tree.find('w:MSM/w:security/w:authEncryption/w:authentication',NS).text=auth
    if encrypted:
        tree.find('w:MSM/w:security/w:sharedKey/w:protected',NS).text='true'
        tree.find('w:MSM/w:security/w:sharedKey/w:keyMaterial',NS).text='ENCRYPTED_FIXTURE'
    return ET.tostring(tree,encoding='unicode')

class FakeWiFi(w.WindowsWiFi):
    def __init__(self,profiles=(),active='TECNO',ssid='TECNO'):
        self.interface='Wi-Fi';self.guid=w.GUID();self.handle=None
        self.saved={name:{'name':name,'xml':text,'flags':flags} for name,text,flags in profiles}
        self.status={'connected':True,'ssid':ssid,'ssid_hex':ssid.encode().hex(),'profile':active}
        self.api=Mock()
        self.api.WlanSetProfile.side_effect=self.install
        self.api.WlanDeleteProfile.side_effect=self.remove
    def get_status(self):return dict(self.status)
    def list_profiles(self):return [{'name':p['name'],'flags':p['flags']} for p in self.saved.values()]
    def get_profile(self,name):return self.saved[name]['xml']
    def install(self,*args):
        info=w.profile_metadata(args[3]);self.saved[info['name']]={'name':info['name'],'flags':args[2],'xml':args[3]}
        return 0
    def remove(self,*args):self.saved.pop(args[2]);return 0

class ProfileReuseTests(unittest.TestCase):
    def test_identity_stable_and_independent_of_password(self):
        first,_=w.create_profile_xml('TECNO','Password111')
        second,_=w.create_profile_xml('TECNO','Password222')
        self.assertEqual(first,second)
        self.assertNotEqual(first,w.create_profile_xml('tecno','Password111')[0])
    def test_unicode_and_xml_characters_preserved(self):
        name,text=w.create_profile_xml('Nhà & <Wi-Fi>','Pass&word123')
        self.assertTrue(w.managed_profile(name))
        self.assertEqual(w.profile_metadata(text)['ssid_hex'],'Nhà & <Wi-Fi>'.encode().hex())
        self.assertEqual(ET.fromstring(text).findtext('w:MSM/w:security/w:sharedKey/w:keyMaterial',namespaces=NS),'Pass&word123')
    def test_current_profile_is_never_rewritten(self):
        text=xml('TECNO');wifi=FakeWiFi([('TECNO',text,0)])
        for _ in range(20):self.assertEqual(wifi.prepare_profile('TECNO','NewPassword123'),'TECNO')
        self.assertEqual(wifi.saved['TECNO']['xml'],text)
        wifi.api.WlanSetProfile.assert_not_called();wifi.api.WlanConnect.assert_not_called()
    def test_active_wpa3_profile_is_reused_without_downgrade(self):
        wifi=FakeWiFi([('TECNO',xml('TECNO',auth='WPA3SAE'),0),
                       ('ADAS-abcdef0123456789',xml('ADAS-abcdef0123456789'),2)])
        self.assertEqual(wifi.prepare_profile('TECNO','NewPassword123'),'TECNO')
        wifi.api.WlanSetProfile.assert_not_called()
    def test_inactive_wpa3_profile_keeps_its_security(self):
        wifi=FakeWiFi([('Destination',xml('Destination','Destination',auth='WPA3SAE'),0)])
        self.assertEqual(wifi.prepare_profile('Destination','NewPassword123'),'Destination')
        self.assertEqual(w.profile_metadata(wifi.saved['Destination']['xml'])['security'][0],'WPA3SAE')
    def test_inactive_existing_profile_preserves_name_scope_and_settings(self):
        wifi=FakeWiFi([('Saved Wi-Fi',xml('Saved Wi-Fi','Destination'),0)])
        self.assertEqual(wifi.prepare_profile('Destination','NewPassword123'),'Saved Wi-Fi')
        args=wifi.api.WlanSetProfile.call_args.args
        self.assertEqual(args[2],0);self.assertTrue(args[5])
        tree=ET.fromstring(args[3])
        self.assertEqual(tree.findtext('w:connectionMode',namespaces=NS),'auto')
        self.assertEqual(tree.findtext('w:MSM/w:security/w:sharedKey/w:keyMaterial',namespaces=NS),'NewPassword123')
        self.assertEqual(len(wifi.saved),1)
    def test_repeated_prepare_of_new_network_creates_one_profile(self):
        wifi=FakeWiFi();names={wifi.prepare_profile('Destination','Password123') for _ in range(20)}
        self.assertEqual(len(names),1);self.assertEqual(len(wifi.saved),1)
        self.assertFalse(wifi.api.WlanSetProfile.call_args_list[0].args[5])
        self.assertTrue(wifi.api.WlanSetProfile.call_args_list[-1].args[5])
    def test_name_collision_does_not_overwrite_another_network(self):
        name,_=w.create_profile_xml('Destination','Password123')
        wifi=FakeWiFi([(name,xml(name,'Unrelated'),2)])
        with self.assertRaisesRegex(RuntimeError,'already exists'):wifi.prepare_profile('Destination','Password123')
        wifi.api.WlanSetProfile.assert_not_called()
    def test_unsupported_existing_security_does_not_create_duplicate(self):
        wifi=FakeWiFi([('Enterprise',xml('Enterprise','Destination',auth='WPA2'),0)])
        with self.assertRaisesRegex(RuntimeError,'unsupported security'):wifi.prepare_profile('Destination','Password123')
        wifi.api.WlanSetProfile.assert_not_called()
    def test_unverified_active_profile_is_left_alone(self):
        wifi=FakeWiFi()
        with self.assertRaisesRegex(RuntimeError,'current Wi-Fi profile'):wifi.prepare_profile('TECNO','Password123')
        wifi.api.WlanSetProfile.assert_not_called()
    def test_group_policy_credentials_not_overwritten(self):
        wifi=FakeWiFi([('Policy',xml('Policy','Destination'),1)])
        self.assertEqual(wifi.prepare_profile('Destination','Password123'),'Policy')
        wifi.api.WlanSetProfile.assert_not_called()

class CleanupTests(unittest.TestCase):
    def fixture(self):
        profiles=[('TECNO',xml('TECNO'),0),('Phong tro 379',xml('Phong tro 379','Phong tro 379'),0)]
        for i in range(6):
            name='ADAS-'+format(i,'016x');ssid='TECNO' if i<4 else 'Phong tro 379'
            profiles.append((name,xml(name,ssid),2))
        return FakeWiFi(profiles)
    def test_six_duplicates_removed_without_touching_connection_or_manual_profiles(self):
        wifi=self.fixture();original={n:r['xml'] for n,r in wifi.saved.items() if not w.managed_profile(n)}
        with tempfile.TemporaryDirectory() as tmp:
            result=wifi.cleanup_duplicate_profiles(Path(tmp)/'backup')
            self.assertEqual(len(result['deleted']),6)
            self.assertEqual(result['before'],result['after'])
            for b in result['backups']:
                data=(Path(tmp)/'backup'/b['file']).read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(),b['sha256'])
                self.assertEqual(ET.fromstring(data).findtext('w:MSM/w:security/w:sharedKey/w:protected',namespaces=NS),'true')
            self.assertEqual(len(result['backups']),8)
        self.assertEqual({n:r['xml'] for n,r in wifi.saved.items()},original)
        wifi.api.WlanConnect.assert_not_called();wifi.api.WlanSetProfile.assert_not_called()
    def test_current_adas_profile_is_the_keeper(self):
        wifi=self.fixture();wifi.status['profile']='ADAS-0000000000000001'
        with tempfile.TemporaryDirectory() as tmp:
            result=wifi.cleanup_duplicate_profiles(Path(tmp)/'backup')
        self.assertIn(wifi.status['profile'],wifi.saved)
        self.assertNotIn(wifi.status['profile'],result['deleted'])
        self.assertIn('TECNO',wifi.saved)
    def test_legacy_wpa2_duplicates_use_existing_wpa3_keepers(self):
        wifi=self.fixture()
        for name in ('TECNO','Phong tro 379'):
            wifi.saved[name]['xml']=xml(name,name,auth='WPA3SAE')
        with tempfile.TemporaryDirectory() as tmp:
            result=wifi.cleanup_duplicate_profiles(Path(tmp)/'backup')
        self.assertEqual(len(result['deleted']),6)
        self.assertEqual(set(wifi.saved),{'TECNO','Phong tro 379'})
    def test_unique_adas_and_nonmanaged_profiles_are_preserved(self):
        wifi=FakeWiFi([('TECNO',xml('TECNO'),0),('ADAS-abcdef0123456789',xml('ADAS-abcdef0123456789','Unique'),2),('ADAS-office',xml('ADAS-office'),0)])
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(wifi.cleanup_duplicate_profiles(Path(tmp)/'backup')['deleted'],[])
        self.assertEqual(len(wifi.saved),3)
    def test_backup_error_prevents_deletion(self):
        wifi=self.fixture()
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'file';path.write_text('occupied')
            with self.assertRaises(OSError):wifi.cleanup_duplicate_profiles(path)
        wifi.api.WlanDeleteProfile.assert_not_called()
    def test_unencrypted_backup_prevents_deletion(self):
        wifi=self.fixture();wifi.saved['TECNO']['xml']=xml('TECNO',encrypted=False)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(RuntimeError,'encrypted'):wifi.cleanup_duplicate_profiles(Path(tmp)/'backup')
        wifi.api.WlanDeleteProfile.assert_not_called()
    def test_connection_change_aborts_before_deletion(self):
        wifi=self.fixture();first=wifi.get_status();changed={**first,'profile':'Other'}
        wifi.get_status=Mock(side_effect=[first,changed])
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(RuntimeError,'connection changed'):wifi.cleanup_duplicate_profiles(Path(tmp)/'backup')
        wifi.api.WlanDeleteProfile.assert_not_called()
    def test_delete_failure_reports_error_and_keeps_backups(self):
        wifi=self.fixture();wifi.api.WlanDeleteProfile.side_effect=None;wifi.api.WlanDeleteProfile.return_value=5
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'backup'
            with self.assertRaisesRegex(RuntimeError,'Windows error 5'):wifi.cleanup_duplicate_profiles(path)
            report=json.loads((path/'cleanup.json').read_text(encoding='utf-8'))
            self.assertEqual(report['deleted'],[]);self.assertIn('error',report)
            self.assertEqual(len(report['backups']),8)
        self.assertIn('TECNO',wifi.saved)
    def test_group_policy_adas_not_deleted(self):
        wifi=FakeWiFi([('TECNO',xml('TECNO'),0),('ADAS-abcdef0123456789',xml('ADAS-abcdef0123456789'),1)])
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(wifi.cleanup_duplicate_profiles(Path(tmp)/'backup')['deleted'],[])
        wifi.api.WlanDeleteProfile.assert_not_called()

class NativeBufferTests(unittest.TestCase):
    def test_profile_list_buffer_is_freed(self):
        wifi=object.__new__(w.WindowsWiFi);wifi.handle=None;wifi.guid=w.GUID();wifi.api=Mock()
        buffer=ctypes.create_string_buffer(ctypes.sizeof(w.PROFILE_LIST_HEADER)+ctypes.sizeof(w.PROFILE_INFO))
        address=ctypes.addressof(buffer);w.PROFILE_LIST_HEADER.from_address(address).count=1
        info=w.PROFILE_INFO.from_address(address+ctypes.sizeof(w.PROFILE_LIST_HEADER));info.name='TECNO';info.flags=2
        def fill(*args):ctypes.cast(args[3],ctypes.POINTER(ctypes.c_void_p))[0]=address;return 0
        wifi.api.WlanGetProfileList.side_effect=fill
        self.assertEqual(wifi.list_profiles(),[{'name':'TECNO','flags':2}]);wifi.api.WlanFreeMemory.assert_called_once()
    def test_profile_xml_buffer_is_freed_without_plaintext_flag(self):
        wifi=object.__new__(w.WindowsWiFi);wifi.handle=None;wifi.guid=w.GUID();wifi.api=Mock()
        buffer=ctypes.create_unicode_buffer(xml('TECNO'))
        def fill(*args):
            self.assertEqual(ctypes.cast(args[5],ctypes.POINTER(w.wintypes.DWORD))[0],0)
            ctypes.cast(args[4],ctypes.POINTER(ctypes.c_void_p))[0]=ctypes.addressof(buffer);return 0
        wifi.api.WlanGetProfile.side_effect=fill
        self.assertEqual(w.profile_metadata(wifi.get_profile('TECNO'))['name'],'TECNO')
        wifi.api.WlanFreeMemory.assert_called_once()

if __name__=='__main__':unittest.main()
