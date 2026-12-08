"""Customer shipment report. The shipment writer stores completion in Pacific wall time."""
import base64
from datetime import date, datetime, time, timedelta
from io import BytesIO
from zoneinfo import ZoneInfo
from openpyxl import Workbook
from openpyxl.styles import Font

PREFIX = '/qc-shift-report/customer-shipments'
HEADERS = ['Ship Date', 'Sales Order', 'Customer PO', 'Item Number', 'Load Number', 'Qty']
SOURCE_ZONE = ZoneInfo('America/Los_Angeles')
LINES = """
 FROM shipment s
 JOIN shipment_line sl ON sl.shipment_id=s.shipment_id AND sl.warehouse_id=s.warehouse_id
 JOIN outbound_order_line ol ON ol.outbound_order_line_id=sl.outbound_order_line_id AND ol.warehouse_id=s.warehouse_id
 JOIN outbound_order o ON o.outbound_order_id=ol.outbound_order_id AND o.warehouse_id=s.warehouse_id
 LEFT JOIN warehouse dest ON dest.warehouse_id=o.transfer_receipt_warehouse_id
 AND o.category='WAREHOUSE_TRANSFER_ORDER' AND o.ship_to_customer_id IS NULL
 LEFT JOIN item i ON i.item_id=ol.item_id
 LEFT JOIN stop st ON st.stop_id=s.stop_id AND st.warehouse_id=s.warehouse_id
 LEFT JOIN trailer_appointment t ON t.trailer_appointment_id=st.trailer_appointment_id AND t.warehouse_id=s.warehouse_id
 WHERE s.warehouse_id=%s AND s.status='DISPATCHED' AND sl.shipped_quantity>0
 AND s.complete_time >= %s AND s.complete_time < %s AND COALESCE(o.ship_to_customer_id,-dest.warehouse_id,0) = %s
"""

def sheet_bytes(customer, start, end, rows, items, total):
    book = Workbook()
    sheet = book.active
    sheet.title = 'Customer Shipments'
    def append(values):
        sheet.append(values)
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value,str):
                cell.data_type = 's'
    append(['Customer',customer])
    append(['Ship date from',start,'Through',end])
    append(['Distinct items',items,'Total shipped qty',total])
    append(['Ship Date','Customer','Sales Order','Customer PO','Item Number','Qty'])
    for row in rows:
        day,order,po,item,_load,qty=row
        append([day,customer,order,po,item,qty])
    sheet.freeze_panes='A5'
    sheet.auto_filter.ref=f'A4:F{sheet.max_row}'
    for cell in sheet[4]:
        cell.font=Font(bold=True)
    for col,width in zip('ABCDEF',(18,30,25,28,28,16)):
        sheet.column_dimensions[col].width=width
    output=BytesIO()
    book.save(output)
    return output.getvalue()

def query(cursor, warehouse, customer_id, customer_name, start, end, zone):
    first,last=date.fromisoformat(start),date.fromisoformat(end)
    if first>last:
        raise ValueError('invalid date range')
    local=ZoneInfo(zone)
    def bound(day):
        return datetime.combine(day,time.min,local).astimezone(SOURCE_ZONE).replace(tzinfo=None)
    cursor.execute("""SELECT s.complete_time AS shipped,o.number AS sales,o.po_number AS po,
       i.name AS item,ol.item_id AS itemId,COALESCE(NULLIF(t.number,''),s.load_number) AS loadNo,
       sl.shipped_quantity AS qty""" + LINES + ' ORDER BY s.complete_time,o.number,i.name,loadNo',
       (warehouse,bound(first),bound(last+timedelta(days=1)),customer_id or 0))
    grouped={}
    items=set()
    for row in cursor.fetchall():
        day=row['shipped'].replace(tzinfo=SOURCE_ZONE).astimezone(local).date().isoformat()
        if not row['item']:
            raise ValueError('Missing item number')
        key=(day,row['sales'],row['po'] or '',row['item'],row['loadNo'] or '')
        grouped[key]=grouped.get(key,0)+int(row['qty'])
        items.add(row['item'])
    rows=[[*key,qty] for key,qty in grouped.items()]
    total=sum(grouped.values())
    workbook=sheet_bytes(customer_name,start,end,rows,len(items),total)
    return dict(customer=customer_name,timezone=zone,itemCount=len(items),qty=total,rows=rows,
                xlsx=base64.b64encode(workbook).decode())

def handle(handler, path, params, api):
    def required(key):
        values=params.get(key,[])
        if len(values)!=1 or not values[0]:
            raise api.ReportError(400,'Missing or invalid '+key)
        return values[0]
    company=api.positive(required('companyId'))
    warehouse=api.positive(required('warehouseId'))
    api.authorize(handler.headers.get('Authorization'),company,warehouse,permission='menu.main.outbound')
    with api.database() as cursor:
        zone=api.load_warehouse_timezone(cursor,company,warehouse)
        cursor.execute("""SELECT customer_id AS id,name FROM customer WHERE company_id=%s
             AND (warehouse_id IS NULL OR warehouse_id=%s) ORDER BY name,customer_id""",(company,warehouse))
        customers=cursor.fetchall()
        cursor.execute("""SELECT DISTINCT -dest.warehouse_id AS id,dest.name FROM outbound_order o
            JOIN warehouse dest ON dest.warehouse_id=o.transfer_receipt_warehouse_id
            WHERE o.warehouse_id=%s AND o.category='WAREHOUSE_TRANSFER_ORDER'
                AND o.ship_to_customer_id IS NULL ORDER BY dest.name""",(warehouse,))
        customers.extend(cursor.fetchall())
        customers.append(dict(id=0,name='Unassigned customer'))
        if path==PREFIX+'/customers':
            return dict(customers=customers,timezone=zone)
        cid=int(required('customer'))
        customer=next((r for r in customers if r['id']==cid),None)
        if not customer:
            raise api.ReportError(400,'Choose a customer in this warehouse')
        return query(cursor,warehouse,cid or None,customer['name'],required('from'),required('to'),zone)
