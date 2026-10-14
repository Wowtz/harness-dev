import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';

@Injectable({ providedIn: 'root' })
export class CustodiaService {
  constructor(private http: HttpClient) {}
  obter(id: string) { return this.http.get<Posicao>(`/api/custodia/${id}`); }
  liquidar(req: any) { return this.http.post('/api/custodia/liquidar', req); }
}
