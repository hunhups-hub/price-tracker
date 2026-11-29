"""โครงข้อมูลเล็ก ๆ ที่ใช้ร่วมกันหลายไฟล์"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Product:
    """สินค้าหนึ่งชิ้นที่อ่านได้จากหน้าเว็บ"""

    name: str
    price: float
    stock: str
    url: str


@dataclass(frozen=True)
class Issue:
    """ปัญหาที่เจอระหว่างดึง (เช่น หน้าโหลดไม่ได้) ไว้แสดงใน sheet "ปัญหาที่พบ" """

    where: str
    reason: str
