import {CommonModule} from '@angular/common';
import {Component,inject,OnDestroy} from '@angular/core';
import {FormsModule} from '@angular/forms';
import {PageHeaderModule} from '@delon/abc/page-header';
import {_HttpClient} from '@delon/theme';
import {Subscription} from 'rxjs';
import {WarehouseService} from './warehouse-layout/services/warehouse.service';

interface Movement {finishedGood:string|null;finishedName:string|null;id:number;posted:string;wo:string;item:string;description:string;qty:number;unit:string;lpn:string;kind:string}
interface Report {orders:number;items:number;totals:Record<string,number>;zone:string;start:string;end:string;rows:Movement[]}

interface Balance {unit:string;issued:number;returned:number;net:number}
interface Material {item:string;description:string;unit:string;rows:Movement[];balance:Balance;open:boolean;limit:number}
interface OrderGroup {finishedGood:string|null;finishedName:string|null;wo:string;materials:Material[];balances:Balance[];count:number;open:boolean}

function book(map: Map<string,Balance>,row:Movement): Balance {
 let b=map.get(row.unit);
 if(!b){b={unit:row.unit,issued:0,returned:0,net:0};map.set(row.unit,b);}
 if(row.qty<0)b.returned-=row.qty;
 else b.issued+=row.qty;
 b.net+=row.qty;
 return b;
}
@Component({
 standalone:true,imports:[CommonModule,FormsModule,PageHeaderModule],
 templateUrl:'./material-issue-records.component.html',
 styleUrls:['./material-issue-records.component.css']
})
export class MaterialIssueRecords implements OnDestroy {
 private api=inject(_HttpClient);private warehouses=inject(WarehouseService);private request?:Subscription;
 start='';end='';wo='';item='';finishedGood='';busy=false;error='';page=1;result?:Report;
 groups:OrderGroup[]=[];balances:Balance[]=[];missingUnits=0;
 private group(rows:Movement[]){
  const orders=new Map<string,OrderGroup>();
  const materials=new Map<OrderGroup,Map<string,Material>>();
  const orderBalances=new Map<OrderGroup,Map<string,Balance>>();
  const all=new Map<string,Balance>();this.missingUnits=0;
  for(const row of rows){
   let order=orders.get(row.wo);
   if(!order){
    order={finishedGood:row.finishedGood,finishedName:row.finishedName,wo:row.wo,materials:[],balances:[],count:0,open:orders.size===0};
    orders.set(row.wo,order);materials.set(order,new Map());orderBalances.set(order,new Map());
   }
   order.count++;
   const byItem=materials.get(order)!;
   const key=JSON.stringify([row.item,row.unit]);
   let material=byItem.get(key);
   if(!material){
    material={item:row.item,description:row.description,unit:row.unit,rows:[],balance:{unit:row.unit,issued:0,returned:0,net:0},open:false,limit:50};
    byItem.set(key,material);order.materials.push(material);
   }
   material.rows.push(row);
   if(!row.unit){this.missingUnits++;continue;}
   const qty=row.qty;
   material.balance.issued+=Math.max(0,qty);
   material.balance.returned+=Math.max(0,-qty);
   material.balance.net+=qty;
   book(all,row);book(orderBalances.get(order)!,row);
  }
  for(const order of orders.values())order.balances=Array.from(orderBalances.get(order)!.values());
  this.groups=Array.from(orders.values());this.balances=Array.from(all.values());
 }
 ngOnDestroy(){this.request?.unsubscribe();}
 run(){
  this.error='';this.result=undefined;this.page=1;
  if(this.start && this.end && this.start>this.end){this.error='Choose an end date on or after the start date.';return;}
  this.request?.unsubscribe();
  const w=this.warehouses.getCurrentWarehouse();if(!w?.id){this.error='Select a warehouse first.';return;}
  this.busy=true;
  this.request=this.api.get('qc-shift-report/material-issues',{companyId:w.companyId,warehouseId:w.id,from:this.start,to:this.end,wo:this.wo.trim(),item:this.item.trim(),finishedGood:this.finishedGood.trim()}).subscribe({
   next:r=>{this.busy=false;if(w.id!==this.warehouses.getCurrentWarehouse()?.id)return;
    if(r?.result!==0||!Array.isArray(r?.data?.rows)){this.error=r?.message||'Report unavailable.';return;}
    this.group(r.data.rows);this.result=r.data;this.start=r.data.start;this.end=r.data.end;},
   error:e=>{this.busy=false;this.error=e?.error?.message||'Unable to load material issue records.';}
  });
 }
}
