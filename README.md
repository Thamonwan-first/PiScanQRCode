# PiScanQRCode

เครื่องสแกนคิวอาร์โค้ดสำหรับ **Raspberry Pi 5 (8 GB)** บน **Raspberry Pi OS Bookworm 64-bit** พร้อมพิมพ์ค่าที่สแกนได้ลงในช่องกรอกของหน้าเว็บ (`https://webapp.slri.or.th/newyear2027/Administrator/star-check`) + กด Enter อัตโนมัติ

## ฮาร์ดแวร์ที่รองรับ
- **Main Board**: Raspberry Pi 5 (8 GB RAM), Bookworm 64-bit
- **AI Accelerator**: Raspberry Pi AI HAT+ 26 TOPS (Hailo-8 M.2, PCIe Gen3)
- **Camera**: Raspberry Pi Camera Module 3 (Sony IMX708, Continuous Autofocus, Mirror Mode)
- **Display**: Raspberry Pi Touch Display 7 นิ้ว แนวตั้ง (`480×800`)

## การติดตั้งบน Raspberry Pi 5
```bash
bash scripts/setup_pi.sh
cp -n config/production.yaml.example config/production.yaml
```

## การใช้งานร่วมกับหน้าเว็บ `star-check`
เปิดหน้าเว็บ `star-check` พร้อมหน้าต่างกล้อง Mirror ด้านบน (`480×260`) ที่ไม่แย่ง Focus จากช่องกรอก:
```bash
bash scripts/launch_star_check.sh
```
หรือถ้ารันเฉพาะตัวสแกนอยู่เบื้องหลัง (ไม่มีหน้าต่างกล้อง) แล้วเปิดเบราว์เซอร์เอง:
```bash
source .venv/bin/activate
python -m piscan.app --headless
```

เมื่อส่อง QR Code หน้ากล้อง โปรแกรมจะ:
1. ตรวจจับด้วย **Hailo-8** + ถอดรหัสด้วย **`zxing-cpp`**
2. ส่งเสียงแจ้งเตือนและบันทึกประวัติลง `data/scans.db`
3. กด **Esc** ปิด Pop-up เก่า (ถ้าค้างอยู่) → โฟกัสช่องกรอกบนหน้าเว็บอัตโนมัติ (ผ่าน Chromium CDP พอร์ต `9222` หรือ `wtype` สำรอง) → พิมพ์รหัส + กด **Enter** → ตั้งเวลา **1.5 วินาทีกด Esc ปิด Pop-up ให้อัตโนมัติ** (ตั้งค่าได้ที่หมวด `web:` และ `keyboard:` ใน `config/production.yaml`)

## การเปิดใช้งานอัตโนมัติเมื่อเปิดเครื่อง (Auto-Start)
**วิธีที่ 1: ใช้ `systemd --user` (แนะนำ — มีรีสตาร์ตอัตโนมัติหากโปรแกรมค้าง/หลุด)**
```bash
mkdir -p ~/.config/systemd/user
cp scripts/piscan.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now piscan.service
```
*(ดู Log: `journalctl --user -u piscan.service -f`)*

**วิธีที่ 2: ใช้ `labwc/autostart`** (เลือกใช้วิธีเดียว อย่าเปิดซ้ำทั้งสองวิธี):
```bash
bash scripts/install_autostart.sh
```

## การรันทดสอบระบบ
```bash
PYTHONPATH=src pytest -v tests/
```
