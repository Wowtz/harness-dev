import { Component, Input } from '@angular/core';
import { CustodiaService } from './services/custodia.service';
@Component({ selector: 'app-posicao', template: '' })
export class PosicaoComponent {
  private _embedded = false;

  constructor(private custodia: CustodiaService) {}

  @Input()
  set embedded(value: boolean) {
    this._embedded = value;
    this.carregar();
  }

  get embedded(): boolean {
    return this._embedded;
  }

  carregar() { this.custodia.obter('x').subscribe(); }
}
