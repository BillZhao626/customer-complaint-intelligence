"""Deterministic Relay Store fixtures. All customers, transactions and policies are invented."""

from datetime import date, timedelta

AS_OF = "2026-12-09"
DEMO_CUSTOMER = "C001"
LOCATIONS = (
    ("WEB", "Relay 直营网店", "online"),
    ("WEST", "西门店", "store"),
    ("RIVER", "滨河店", "store"),
    ("NORTH", "北站店", "store"),
)
SIZED = ("S", "M", "L", "XL", "XXL")
COLORS = ("标准款", "黑色", "蓝色")
# Product options, base price in cents, and a verified customer-facing description.
CATALOG = (
    ("BAG", "轻便帆布包", "accessories", COLORS, 6900, "棉帆布，建议用冷水手洗后晾干。"),
    ("TOP", "圆领上衣", "apparel", SIZED, 8900, "棉混纺圆领上衣，建议反面冷水洗。"),
    ("KNIT", "针织衫", "apparel", SIZED, 15900, "针织开衫，建议平铺晾干。"),
    ("SHOE", "轻跑鞋", "apparel", ("36","37","38","39","40","41"), 23900, "织物鞋面，建议用湿布清洁。"),
    ("PANT", "直筒长裤", "apparel", SIZED, 12900, "直筒日常长裤，裤脚保留原厂缝线。"),
    ("SHIRT", "亚麻衬衫", "apparel", SIZED, 13900, "亚麻混纺，反面轻柔洗涤。"),
    ("MUG", "保温杯", "home", ("350ml","500ml","750ml"), 5900, "内胆为不锈钢，杯盖可拆洗。"),
    ("MAT", "瑜伽垫", "accessories", ("4mm","6mm","8mm"), 9800, "TPE 表层，以湿布擦拭后阴干。"),
    ("LAMP", "阅读台灯", "electronics", COLORS, 11900, "三档调光，含 USB-C 电源线。"),
    ("HEAD", "无线耳机", "electronics", COLORS, 19900, "随附充电盒和三对入耳胶塞。"),
    ("PACK", "通勤背包", "accessories", COLORS, 18900, "主隔层可放 15 英寸以内的电脑。"),
    ("GLASS", "玻璃餐盒", "home", ("600ml","900ml","1200ml"), 4600, "高硼硅玻璃盒，盒盖须单独清洁。"),
    ("CHAIR", "折叠椅", "home", COLORS, 17900, "随箱含展开及折叠说明。"),
    ("COFFEE", "滴漏咖啡机", "electronics", COLORS, 26900, "可拆洗滤篮，断电后可取出清洗。"),
    ("TOWEL", "浴巾套装", "home", COLORS, 7900, "两条棉浴巾，首次使用前可单独清洗。"),
    ("CASE", "旅行收纳袋", "accessories", ("小号","中号","大号"), 3900, "套装内含两只收纳袋。"),
)

POLICIES = (
    ("APPAREL-30", "apparel", 30, "相关部位或尺码标签的照片",
     "签收后 30 天内可申请换货核查。尺码与品相需核实，提交申请不会预留库存。", "2026-09-01"),
    ("HOME-14", "home", 14, "商品问题及包装的照片",
     "签收后 14 天内可申请退换核查。缺件可先核对装箱清单。", "2026-09-01"),
    ("ACCESS-21", "accessories", 21, "问题部位的照片",
     "签收后 21 天内可申请退换核查。", "2026-09-01"),
    ("ELECTRONICS-14", "electronics", 14, "问题部位或型号标签的照片",
     "签收后 14 天内可申请退换核查。无法安全继续使用的商品可优先请客服核查。", "2026-09-01"),
)

# These published fixture policies explicitly cover returns as well as exchanges.
# The apparel policy only specifies an exchange window.
RETURN_WINDOWS = tuple((days, pid, terms) for pid, _, days, _, terms, _ in POLICIES if pid != "APPAREL-30")

# Order, product, variant, store, status, days since placement/delivery, regular entry.
DEMO_ORDERS = (
    ("BAG-1027","BAG",0,"WEST","pickup",5,None,1),
    ("TOP-1158","TOP",2,"WEB","delivered",7,2,1),
    ("KNIT-2064","KNIT",1,"WEB","delivered",48,40,0),
    ("REF-4401","MUG",1,"WEB","delivered",16,11,1),
    ("REF-4402","HEAD",0,"NORTH","delivered",19,15,1),
    ("RJT-301","SHOE",2,"WEB","delivered",6,2,1),
    ("RJT-302","PANT",1,"RIVER","delivered",10,3,1),
    ("RJT-303","SHIRT",2,"WEB","shipped",5,None,1),
    ("RJT-304","GLASS",1,"WEB","delivered",7,2,1),
    ("RJT-305","PACK",2,"NORTH","shipped",12,None,1),
    ("RJT-306","COFFEE",0,"RIVER","delivered",10,6,1),
    ("RJT-307","LAMP",1,"NORTH","processing",3,None,1),
    ("RJT-308","CASE",0,"WEB","delivered",4,0,1),
    ("RJT-309","CHAIR",1,"RIVER","delivered",34,31,0),
    ("RJT-310","TOWEL",1,"WEB","delivered",8,4,1),
    ("RJT-311","MAT",1,"NORTH","delivered",10,4,1),
    ("RJT-312","SHOE",1,"RIVER","delivered",5,1,1),
    ("RJT-313","PANT",2,"NORTH","delivered",50,44,0),
    ("RJT-314","SHIRT",1,"WEB","cancelled",10,None,0),
    ("RJT-315","GLASS",0,"RIVER","delivered",7,3,1),
    ("RJT-316","COFFEE",2,"NORTH","delivered",5,1,1),
    ("RJT-317","LAMP",0,"WEB","shipped",6,None,1),
    ("RJT-318","PACK",1,"WEB","delivered",10,4,1),
    ("RJT-319","TOWEL",0,"NORTH","delivered",36,31,0),
)


def day(days):
    return str(date.fromisoformat(AS_OF) - timedelta(days=days))


def seed(db):
    db.executemany("INSERT INTO store_locations VALUES (?,?,?)", LOCATIONS)
    db.executemany("INSERT INTO store_customers VALUES (?,?)",
                   [(f"C{i:03}", f"模拟客户 {i:02}") for i in range(1, 13)])
    db.executemany("INSERT INTO store_policies(id,category,exchange_days,evidence_hint,terms,effective_on) VALUES (?,?,?,?,?,?)", POLICIES)
    items = {}
    for pid, name, category, variants, base, desc in CATALOG:
        db.execute("INSERT INTO store_products VALUES (?,?,?,?)", (pid, name, category, desc))
        items[pid] = []
        for index, variant in enumerate(variants):
            sku = f"{pid}-{index+1:02}"
            price = base + index * 300
            items[pid].append((sku, price))
            db.execute("INSERT INTO store_skus VALUES (?,?,?,?)", (sku, pid, variant, price))
            for loc_index, (loc, _, _) in enumerate(LOCATIONS):
                # The online XL has no count. L is verified sold out and XXL is available.
                if (pid, variant, loc) == ("TOP", "XL", "WEB"):
                    continue
                quantity = (len(pid) + index * 3 + loc_index * 2) % 12
                if (pid, variant, loc) == ("TOP", "L", "WEB"):
                    quantity = 0
                db.execute("INSERT INTO store_inventory VALUES (?,?,?,?)", (loc, sku, quantity, AS_OF))

    def add_order(row, customer, *, listed=False):
        id_, product, variant_index, loc, status, placed, delivered, entry = row
        sku, price = items[product][variant_index]
        label = next(p[1] for p in CATALOG if p[0] == product) if listed else None
        db.execute("INSERT INTO store_orders VALUES (?,?,?,?,?,?,?,?)",
                   (id_, customer, loc, label, status, day(placed),
                    day(delivered) if delivered is not None else None, entry))
        quantity = 2 if id_ == "RJT-301" else 1
        db.execute("INSERT INTO store_order_items VALUES (?,?,?,?,?)", (id_, 1, sku, quantity, price))
        if id_ == "RJT-304":
            second_sku, second_price = items["TOWEL"][0]
            db.execute("INSERT INTO store_order_items VALUES (?,?,?,?,?)",
                       (id_, 2, second_sku, 1, second_price))
        if status in ("pickup", "delivered", "shipped"):
            location = "西门自提点" if status == "pickup" else "市内中转站" if status == "shipped" else None
            shipment = "TR-" + id_
            db.execute("INSERT INTO store_shipments VALUES (?,?,?,?,?,?)",
                       (shipment, id_, "Relay 模拟配送", status, location,
                        day(delivered) if delivered is not None else day(1)))
            # A two-unit purchase can have one recorded unit in its first shipment.
            db.execute("INSERT INTO store_shipment_items VALUES (?,?,?,?)", (shipment, id_, 1, 1))
            if id_ == "RJT-304":
                db.execute("INSERT INTO store_shipment_items VALUES (?,?,?,?)", (shipment, id_, 2, 1))

    for index, row in enumerate(DEMO_ORDERS):
        add_order(row, DEMO_CUSTOMER, listed=index < 3)
    order_states = ("delivered", "shipped", "delivered", "processing", "cancelled")
    for index in range(56):
        product = CATALOG[index % len(CATALOG)]
        status = order_states[index % len(order_states)]
        row = (f"RS-{index+1:04}", product[0], index % len(product[3]),
               LOCATIONS[index % len(LOCATIONS)][0], status, 10+index % 27,
               6+index % 25 if status == "delivered" else None, int(status != "cancelled"))
        add_order(row, f"C{2+index % 11:03}")
    db.executemany("""INSERT INTO store_refunds (id,order_id,amount_cents,status,updated_at)
        VALUES (?,?,?,?,?)""", (
        ("RF-441","REF-4401",6200,"processing","2026-12-08"),
        ("RF-442","REF-4402",19900,"completed","2026-12-07"),
        ("RF-443","RJT-313",13500,"awaiting_return","2026-12-09"),
    ))


def seed_return_demo(db):
    """Known records from separate simulated orders, expressed independently of customer messages."""
    orders = (("RTN-320", "跑鞋退货"), ("RTN-321", "毛巾与保温杯订单"), ("RTN-322", "收纳袋退货"))
    db.executemany("INSERT INTO store_orders VALUES (?,?,'WEB',?,'delivered',?,?,1)",
                   [(order, DEMO_CUSTOMER, label, day(16), day(12)) for order, label in orders])
    for order, line, sku in (("RTN-320", 1, "SHOE-02"), ("RTN-321", 1, "TOWEL-02"),
                             ("RTN-321", 2, "MUG-01"), ("RTN-322", 1, "CASE-01")):
        db.execute("""INSERT INTO store_order_items SELECT ?,?,id,1,price_cents
            FROM store_skus WHERE id=?""", (order, line, sku))
    db.executemany("INSERT INTO store_return_authorizations VALUES (?,?,1,?,?,?,?)", (
        ("RA-R320", "RTN-320", day(6), "self_post", "customer", None),
        ("RA-R321", "RTN-321", day(8), "self_post", "customer", None),
        ("RA-R322", "RTN-322", day(2), "prepaid_label", "store", "RTLBL322"),
    ))
    db.executemany("INSERT INTO store_return_events VALUES (?,?,?,?)", (
        ("RE-320-1", "RA-R320", "carrier_accepted", day(4)),
        ("RE-320-2", "RA-R320", "carrier_delivered", day(1)),
        ("RE-321-1", "RA-R321", "carrier_accepted", day(5)),
        ("RE-321-2", "RA-R321", "carrier_delivered", day(3)),
        ("RE-321-3", "RA-R321", "warehouse_received", day(2)),
    ))
    db.execute("INSERT INTO store_return_postage VALUES ('POST-321','RA-R321',950,?)", (day(2),))
    db.execute("""INSERT INTO store_refunds (id,order_id,amount_cents,status,updated_at,return_id)
        VALUES ('RF-321','RTN-321',6200,'processing',?,'RA-R321')""", (day(1),))
