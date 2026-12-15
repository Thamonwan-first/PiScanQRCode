# PiScanQRCode

เครื่องสแกนคิวอาร์โค้ดบันทึกผู้ได้รับรางวัลและส่งเข้า Web API สำหรับ **Raspberry Pi 5 (8 GB)** บน **Raspberry Pi OS Bookworm 64-bit**

## ฮาร์ดแวร์ที่รองรับ
- **Main Board**: Raspberry Pi 5 (8 GB RAM), Bookworm 64-bit
- **AI Accelerator**: Raspberry Pi AI HAT+ 26 TOPS (Hailo-8 M.2, PCIe Gen3)
- **Camera**: Raspberry Pi Camera Module 3 (Sony IMX708, Continuous Autofocus, Mirror Mode)
- **Display**: Raspberry Pi Touch Display 7 นิ้ว แนวตั้ง (`480×800`)

## การติดตั้งบน Raspberry Pi 5
```bash
bash scripts/setup_pi.sh
```

## การตั้งค่า Web API ปลายทาง (Production)
คัดลอกไฟล์แม่แบบเพื่อแยกค่าเครื่องจริงออกจาก Git (ถ้ายังไม่มี `config/production.yaml`):
```bash
cp config/production.yaml.example config/production.yaml
```
จากนั้นแก้ไข `config/production.yaml` ในส่วน `api:` เพื่อใส่เส้น API จริงของระบบ (ตั้ง `api.enabled: false` ไว้ก่อนได้เพื่อทดสอบสแกนดูผลบนจอ):
```yaml
api:
  enabled: true
  url: "https://your-domain.com/api/prize/claim"
  method: "POST"
  headers:
    Authorization: "Bearer YOUR_API_TOKEN"
  payload_field: "qr_code"
  response_mapping:
    success_field: "success"
    status_field: "status"
    winner_name_field: "winner_name"
    prize_name_field: "prize_name"
    message_field: "message"
```
หรือกำหนดผ่าน Environment Variables (`.env` ร่วมกับ `piscan.service`): `PISCAN_API_URL`, `PISCAN_API_TOKEN`, `PISCAN_API_KEY`, `PISCAN_DEVICE_ID`

## การรันทดสอบระบบ
รันชุดทดสอบอัตโนมัติ:
```bash
PYTHONPATH=src pytest -v tests/
```
