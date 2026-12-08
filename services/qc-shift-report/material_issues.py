from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

# The inventory movement is recorded once per LPN when it reaches the line.
ISSUE = """SELECT STRAIGHT_JOIN a.inventory_activity_id id,a.activity_datetime posted,w.work_order_id order_id,i.name item,i.description description,
 a.quantity qty,a.lpn, a.item_package_type_id pack,'Issue' kind
 FROM inventory_activity a IGNORE INDEX (idx_inventory_activity_wh_lpn_tx) LEFT JOIN pick p ON p.pick_id=a.pick_id AND p.warehouse_id=a.warehouse_id
 LEFT JOIN (SELECT warehouse_id,pick_id,MIN(work_order_line_id) line_id FROM cancelled_pick
 WHERE work_order_line_id IS NOT NULL GROUP BY warehouse_id,pick_id HAVING COUNT(DISTINCT work_order_line_id)=1) cp
 ON p.work_order_line_id IS NULL AND cp.pick_id=a.pick_id AND cp.warehouse_id=a.warehouse_id
 JOIN work_order_line wl ON wl.work_order_line_id=COALESCE(p.work_order_line_id,cp.line_id) AND wl.item_id=a.item_id
 JOIN work_order w ON w.work_order_id=wl.work_order_id AND w.warehouse_id=a.warehouse_id
 JOIN item i ON i.item_id=a.item_id
 JOIN (SELECT DISTINCT pl.warehouse_id,loc.name FROM production_line pl JOIN location loc ON loc.location_id=pl.inbound_stage_location_id) stage ON stage.warehouse_id=a.warehouse_id AND stage.name=a.to_value
 WHERE a.warehouse_id=%s AND a.activity_datetime >= %s AND a.activity_datetime < %s
 AND a.type='INVENTORY_MOVEMENT' AND a.pick_id IS NOT NULL AND a.from_value<>a.to_value

 """
RETURN = """SELECT a.inventory_activity_id id,a.activity_datetime posted,
 (SELECT MIN(w.work_order_id) FROM work_order w JOIN work_order_line wl USING(work_order_id)
 WHERE w.warehouse_id=a.warehouse_id AND wl.item_id=a.item_id AND
 (w.number=a.document_number OR CAST(wl.work_order_line_id AS CHAR)=a.document_number OR CAST(w.work_order_id AS CHAR)=a.document_number)
 HAVING COUNT(DISTINCT w.work_order_id)=1) order_id,
 i.name item,i.description description,-ABS(a.quantity) qty,a.lpn,a.item_package_type_id pack,'Return' kind
 FROM inventory_activity a IGNORE INDEX (idx_inventory_activity_wh_lpn_tx) JOIN item i ON i.item_id=a.item_id WHERE a.warehouse_id=%s
 AND a.activity_datetime >= %s AND a.activity_datetime < %s AND a.type='WORK_ORDER_RETURN_MATERIAL'"""
def query(cursor,warehouse,zone,start,end,work_order='',item='',finished_good=''):
    tz=ZoneInfo(zone)
    first=date.fromisoformat(start)
    last=date.fromisoformat(end)
    if first>last: raise ValueError('Start date must precede the end date')
    def utc(day):
        return datetime.combine(day,time.min,tz).astimezone(timezone.utc).replace(tzinfo=None)
    args=[warehouse,utc(first),utc(last+timedelta(days=1))]*2
    sql="""SELECT r.*,COALESCE(wo.number,'') wo,fg.name finishedGood,fg.description finishedName, (SELECT IF(COUNT(DISTINCT u.name)=1,MIN(u.name),NULL) FROM item_unit_of_measure m
       JOIN unit_of_measure u USING(unit_of_measure_id) WHERE m.item_package_type_id=r.pack AND m.quantity=1) unit
       FROM ("""+ISSUE+" UNION ALL "+RETURN+""") r LEFT JOIN work_order wo ON wo.work_order_id=r.order_id
       LEFT JOIN item fg ON fg.item_id=wo.item_id WHERE 1=1"""
    for field,value in [('wo.number',work_order),('r.item',item)]:
        if value:
            sql+=' AND '+field+'=%s'
            args.append(value)
    if finished_good:
        sql+=' AND (LOCATE(%s,fg.name)>0 OR LOCATE(%s,fg.description)>0)'
        args.extend([finished_good,finished_good])
    cursor.execute(sql+' ORDER BY posted DESC,id DESC',args)
    rows=cursor.fetchall()
    totals={}
    for r in rows:
        r['posted']=r['posted'].replace(tzinfo=timezone.utc).astimezone(tz).strftime('%Y-%m-%d %H:%M:%S')
        r['qty']=int(r['qty'])
        if r['unit']: totals[r['unit']]=totals.get(r['unit'],0)+r['qty']
    return dict(rows=rows,orders=len({r['wo'] for r in rows if r['wo']}),items=len({r['item'] for r in rows}),totals=totals)
def handle(api,handler,params):
    if set(params)-{'companyId','warehouseId','from','to','wo','item','finishedGood'} or any(len(v)!=1 for v in params.values()):
        raise api.ReportError(400,'Invalid report filters')
    def arg(k): return params.get(k,[''])[0].strip()
    company=api.positive(arg('companyId'));warehouse=api.positive(arg('warehouseId'))
    api.authorize(handler.headers.get('Authorization'),company,warehouse,permission='/work-order/work-order')
    with api.database() as cursor:
        zone=api.load_warehouse_timezone(cursor,company,warehouse)
        today=datetime.now(ZoneInfo(zone)).date().isoformat()
        start=arg('from') or arg('to') or today;end=arg('to') or start
        try: result=query(cursor,warehouse,zone,start,end,arg('wo'),arg('item'),arg('finishedGood'))
        except (ValueError,OverflowError): raise api.ReportError(400,'Enter a valid date range')
    return dict(result,zone=zone,start=start,end=end)
