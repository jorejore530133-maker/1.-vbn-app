import os
import json
import hashlib
import hmac
import time
from kivy.app import App
from kivy.uix.screenmanager import ScreenManager, Screen
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput
from kivy.uix.button import Button
from kivy.uix.scrollview import ScrollView
from kivy.core.window import Window

Window.clearcolor = (0.05, 0.07, 0.09, 1)

VAULT_SIZE = 131072  # 128 KB
OFFSET_MASTER = 4096
OFFSET_DECOY = 69632
BLOCK_SIZE = 32768
NONCE_SIZE = 16
TAG_SIZE = 32
OVERHEAD = NONCE_SIZE + TAG_SIZE  # 48 bytes


class CryptoEngine:
    @staticmethod
    def get_vault_path():
        app = App.get_running_app()
        folder = app.user_data_dir if app else "."
        os.makedirs(folder, exist_ok=True)
        return os.path.join(folder, "vbn_fortress.dat")

    @staticmethod
    def derive_keys(pin, salt):
        master_key = hashlib.pbkdf2_hmac('sha256', pin.encode('utf-8'), salt, 200000, dklen=64)
        return master_key[:32], master_key[32:]  # enc_key, mac_key

    @staticmethod
    def xor_stream(data, enc_key, nonce):
        out = bytearray(len(data))
        counter = 0
        for i in range(0, len(data), 32):
            block_key = hmac.new(enc_key, nonce + counter.to_bytes(8, 'big'), hashlib.sha256).digest()
            chunk = data[i:i+32]
            for j in range(len(chunk)):
                out[i+j] = chunk[j] ^ block_key[j]
            counter += 1
        return bytes(out)

    @classmethod
    def vault_exists(cls):
        return os.path.exists(cls.get_vault_path())

    @classmethod
    def init_vault(cls, master_pin, decoy_pin):
        container = bytearray(os.urandom(VAULT_SIZE))
        m_salt = os.urandom(16)
        d_salt = os.urandom(16)
        container[0:16] = m_salt
        container[16:32] = d_salt

        m_data = {"type": "MASTER", "balance": 0.0, "txs": []}
        d_data = {"type": "DECOY", "balance": 0.0, "txs": []}

        m_enc, m_mac = cls.derive_keys(master_pin, m_salt)
        d_enc, d_mac = cls.derive_keys(decoy_pin, d_salt)
        cls._write_slot(container, OFFSET_MASTER, m_enc, m_mac, m_data)
        cls._write_slot(container, OFFSET_DECOY, d_enc, d_mac, d_data)

        with open(cls.get_vault_path(), "wb") as f:
            f.write(container)

    @classmethod
    def _write_slot(cls, container, offset, enc_key, mac_key, data_dict):
        raw = json.dumps(data_dict).encode('utf-8')
        max_plain = BLOCK_SIZE - OVERHEAD
        payload = b"VBN2" + len(raw).to_bytes(4, 'big') + raw
        if len(payload) > max_plain:
            data_dict["txs"] = data_dict.get("txs", [])[:50]
            raw = json.dumps(data_dict).encode('utf-8')
            payload = b"VBN2" + len(raw).to_bytes(4, 'big') + raw
        padded = payload + os.urandom(max_plain - len(payload))
        nonce = os.urandom(NONCE_SIZE)
        ciphertext = cls.xor_stream(padded, enc_key, nonce)
        tag = hmac.new(mac_key, nonce + ciphertext, hashlib.sha256).digest()
        container[offset:offset+BLOCK_SIZE] = nonce + tag + ciphertext

    @classmethod
    def unlock(cls, pin):
        path = cls.get_vault_path()
        if not os.path.exists(path):
            return None, None
        with open(path, "rb") as f:
            container = bytearray(f.read())
        if len(container) != VAULT_SIZE:
            return None, None

        m_salt = bytes(container[0:16])
        d_salt = bytes(container[16:32])

        for offset, salt in [(OFFSET_MASTER, m_salt), (OFFSET_DECOY, d_salt)]:
            enc_key, mac_key = cls.derive_keys(pin, salt)
            block = bytes(container[offset:offset+BLOCK_SIZE])
            nonce = block[:NONCE_SIZE]
            tag = block[NONCE_SIZE:OVERHEAD]
            ciphertext = block[OVERHEAD:]
            expected_tag = hmac.new(mac_key, nonce + ciphertext, hashlib.sha256).digest()
            if not hmac.compare_digest(tag, expected_tag):
                continue
            dec = cls.xor_stream(ciphertext, enc_key, nonce)
            if dec[:4] == b"VBN2":
                length = int.from_bytes(dec[4:8], 'big')
                if 0 < length <= len(dec) - 8:
                    raw = dec[8:8+length]
                    return json.loads(raw.decode('utf-8')), (offset, enc_key, mac_key)
        return None, None

    @classmethod
    def save_data(cls, slot_info, data_dict):
        offset, enc_key, mac_key = slot_info
        with open(cls.get_vault_path(), "rb") as f:
            container = bytearray(f.read())
        cls._write_slot(container, offset, enc_key, mac_key, data_dict)
        with open(cls.get_vault_path(), "wb") as f:
            f.write(container)

    @classmethod
    def destroy_vault(cls):
        path = cls.get_vault_path()
        if os.path.exists(path):
            with open(path, "wb") as f:
                f.write(os.urandom(VAULT_SIZE))
                f.flush()
                os.fsync(f.fileno())
            os.remove(path)


class SetupScreen(Screen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        layout = BoxLayout(orientation='vertical', padding=30, spacing=15)
        layout.add_widget(Label(text="VBN FORTRESS SETUP", font_size='24sp', bold=True, color=(0.35, 0.65, 1, 1)))
        layout.add_widget(Label(text="Create 128KB Dual-Vault Container", font_size='14sp', color=(0.6, 0.6, 0.6, 1)))

        self.m_pin = TextInput(hint_text="Master PIN (6-12 digits)", password=True, input_filter='int', multiline=False, font_size='18sp', size_hint_y=None, height=50)
        self.d_pin = TextInput(hint_text="Decoy PIN (6-12 digits)", password=True, input_filter='int', multiline=False, font_size='18sp', size_hint_y=None, height=50)
        self.status = Label(text="", color=(1, 0.3, 0.3, 1), font_size='14sp')

        btn = Button(text="INITIALIZE VAULTS", background_color=(0.14, 0.53, 0.21, 1), font_size='16sp', bold=True, size_hint_y=None, height=55)
        btn.bind(on_press=self.create_vaults)

        layout.add_widget(self.m_pin)
        layout.add_widget(self.d_pin)
        layout.add_widget(self.status)
        layout.add_widget(btn)
        self.add_widget(layout)

    def create_vaults(self, instance):
        mp = self.m_pin.text.strip()
        dp = self.d_pin.text.strip()
        if not (mp.isdigit() and 6 <= len(mp) <= 12):
            self.status.text = "Master PIN must be 6-12 digits."
            return
        if not (dp.isdigit() and 6 <= len(dp) <= 12) or dp == mp:
            self.status.text = "Decoy PIN must be 6-12 digits and differ from Master."
            return
        CryptoEngine.init_vault(mp, dp)
        self.m_pin.text = ""
        self.d_pin.text = ""
        self.status.text = ""
        self.manager.current = "unlock"


class UnlockScreen(Screen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        layout = BoxLayout(orientation='vertical', padding=30, spacing=15)
        layout.add_widget(Label(text="VBN FORTRESS", font_size='26sp', bold=True, color=(0.35, 0.65, 1, 1)))
        self.pin_input = TextInput(hint_text="Enter Vault PIN", password=True, input_filter='int', multiline=False, font_size='18sp', size_hint_y=None, height=50)
        self.status = Label(text="", color=(1, 0.3, 0.3, 1), font_size='14sp')

        btn = Button(text="UNLOCK VAULT", background_color=(0.18, 0.45, 0.85, 1), font_size='16sp', bold=True, size_hint_y=None, height=55)
        btn.bind(on_press=self.do_unlock)

        layout.add_widget(self.pin_input)
        layout.add_widget(self.status)
        layout.add_widget(btn)
        self.add_widget(layout)

    def do_unlock(self, instance):
        pin = self.pin_input.text.strip()
        self.pin_input.text = ""
        data, slot_info = CryptoEngine.unlock(pin)
        if data is None:
            self.status.text = "Access Denied."
            return
        self.status.text = ""
        vault_screen = self.manager.get_screen("vault")
        vault_screen.load_session(data, slot_info)
        self.manager.current = "vault"


class VaultScreen(Screen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.data = None
        self.slot_info = None

        layout = BoxLayout(orientation='vertical', padding=20, spacing=10)
        self.balance_lbl = Label(text="Balance: $0.00", font_size='24sp', bold=True, color=(0.3, 0.9, 0.5, 1), size_hint_y=None, height=50)
        self.amount_input = TextInput(hint_text="Amount (USD)", input_filter='float', multiline=False, font_size='16sp', size_hint_y=None, height=45)
        self.status = Label(text="", color=(1, 0.4, 0.4, 1), font_size='13sp', size_hint_y=None, height=25)

        btn_row = BoxLayout(spacing=10, size_hint_y=None, height=48)
        dep_btn = Button(text="+ DEPOSIT", background_color=(0.14, 0.53, 0.21, 1), bold=True)
        dep_btn.bind(on_press=lambda _: self.modify_balance(1))
        wd_btn = Button(text="- SPEND", background_color=(0.75, 0.45, 0.1, 1), bold=True)
        wd_btn.bind(on_press=lambda _: self.modify_balance(-1))
        btn_row.add_widget(dep_btn)
        btn_row.add_widget(wd_btn)

        scroll = ScrollView()
        self.tx_box = BoxLayout(orientation='vertical', size_hint_y=None, spacing=5)
        self.tx_box.bind(minimum_height=self.tx_box.setter('height'))
        scroll.add_widget(self.tx_box)

        ctrl_row = BoxLayout(spacing=10, size_hint_y=None, height=48)
        lock_btn = Button(text="LOCK VAULT", background_color=(0.25, 0.35, 0.55, 1))
        lock_btn.bind(on_press=self.lock_vault)
        wipe_btn = Button(text="PANIC WIPE", background_color=(0.75, 0.15, 0.15, 1))
        wipe_btn.bind(on_press=self.panic_wipe)
        ctrl_row.add_widget(lock_btn)
        ctrl_row.add_widget(wipe_btn)

        layout.add_widget(self.balance_lbl)
        layout.add_widget(self.amount_input)
        layout.add_widget(btn_row)
        layout.add_widget(self.status)
        layout.add_widget(scroll)
        layout.add_widget(ctrl_row)
        self.add_widget(layout)

    def load_session(self, data, slot_info):
        self.data = data
        self.slot_info = slot_info
        self.refresh_ui()

    def refresh_ui(self):
        bal = self.data.get("balance", 0.0)
        self.balance_lbl.text = f"Balance: ${bal:,.2f}"
        self.tx_box.clear_widgets()
        for tx in self.data.get("txs", [])[:25]:
            lbl = Label(text=f"{tx['time']} | {tx['kind']} ${tx['amount']:,.2f}", size_hint_y=None, height=30, color=(0.85, 0.85, 0.85, 1))
            self.tx_box.add_widget(lbl)

    def modify_balance(self, sign):
        try:
            amt = float(self.amount_input.text.strip())
            if amt <= 0:
                raise ValueError
        except ValueError:
            self.status.text = "Enter a valid positive amount."
            return

        if sign < 0 and self.data["balance"] < amt:
            self.status.text = "Insufficient balance."
            return

        self.data["balance"] += sign * amt
        self.data["txs"].insert(0, {
            "kind": "IN" if sign > 0 else "OUT",
            "amount": amt,
            "time": time.strftime("%Y-%m-%d %H:%M")
        })
        CryptoEngine.save_data(self.slot_info, self.data)
        self.amount_input.text = ""
        self.status.text = ""
        self.refresh_ui()

    def lock_vault(self, instance):
        self.data = None
        self.slot_info = None
        self.manager.current = "unlock"

    def panic_wipe(self, instance):
        CryptoEngine.destroy_vault()
        self.data = None
        self.slot_info = None
        self.manager.current = "setup"


class VBNFortressApp(App):
    def build(self):
        sm = ScreenManager()
        sm.add_widget(SetupScreen(name="setup"))
        sm.add_widget(UnlockScreen(name="unlock"))
        sm.add_widget(VaultScreen(name="vault"))
        sm.current = "unlock" if CryptoEngine.vault_exists() else "setup"
        return sm


if __name__ == "__main__":
    VBNFortressApp().run()