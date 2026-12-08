import { Component } from '@angular/core';
import { PageHeaderModule } from '@delon/abc/page-header';

@Component({
  standalone: true,
  imports: [PageHeaderModule],
  template: `<page-header title="Customer Shipments"></page-header>
    <iframe src="/customer-shipments.html" title="Customer Shipments" style="display:block;width:100%;height:calc(100dvh - 175px);min-height:400px;border:0"></iframe>`
})
export class CustomerShipmentReport {}
