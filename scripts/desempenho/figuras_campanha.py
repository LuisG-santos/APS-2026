"""Figuras de campanha com paineis individuais para o relatorio impresso."""
import numpy as np
import graficos


class EscritorFiguras:
    def __init__(self,pasta,fontes,habilitado=True):
        self.habilitado=habilitado;self.pasta=pasta
        self.rotulo='SIMULADO' if any(f['tipo_evidencia']=='simulado' for f in fontes) else 'COLETA'
        self.pdf=None
        if habilitado:
            import matplotlib
            matplotlib.use('Agg')
            import matplotlib.pyplot as plt
            from matplotlib.backends.backend_pdf import PdfPages
            self.plt=plt;self.pdf=PdfPages(pasta/'relatorio-campanha.pdf')

    def salvar(self,fig,nome,pdf=True):
        fig.savefig(self.pasta/(nome+'.png'),dpi=170)
        if pdf:self.pdf.savefig(fig)
        self.plt.close(fig)

    def temporal(self,d,origem,limite_ms):
        if not self.habilitado:return
        m=d['metadata'];duracao=max(m['observado_s'],max(float(r['fim_s']) for r in d['http']))
        j=graficos.agregar(d['http'],duracao,5);ts=[(w['inicio_s']+w['fim_s'])/2 for w in j]
        nome=f"r{origem['repeticao']}-t{origem['tentativa']}-{origem['cenario']}"
        total=len(d['http']);falhas=sum(r['resultado']!='sucesso' for r in d['http'])
        titulo=f"{self.rotulo} | {origem['cenario']} | rep. {origem['repeticao']}, tentativa {origem['tentativa']}"
        detalhe=f"Run {m['run_id']} | bruto: {falhas}/{total} falhas ({graficos.formatar_percentual(100*falhas/total)}%)"
        obs=d['observacoes']
        def numero(v):return float(v) if v is not None and v!='' else np.nan
        def desenhar(ax,i):
            if i==0:
                for campo,cor in [('p50_ms','#2878b5'),('p95_ms','#d18b00'),('p99_ms','#b63d45')]:ax.plot(ts,[numero(w[campo]) for w in j],'.-',label=campo[:3].upper(),color=cor)
                pequenas=[w for w in j if 0<w['sucessos']<100]
                ax.scatter([(w['inicio_s']+w['fim_s'])/2 for w in pequenas],[w['p99_ms'] for w in pequenas],marker='x',s=22,color='black',label='n < 100 sucessos')
                ax.axhline(limite_ms,color='gray',ls=':',label=f'Patamar {limite_ms:g} ms');ax.set_ylabel('Latencia (ms)')
            elif i==1:
                for k,label in [('sucessos_por_s','Sucessos/s'),('falhas_por_s','Falhas/s')]:ax.plot(ts,[graficos.taxa_para_plot(w,m,k) for w in j],'.-',label=label)
                ax.set_ylabel('Conclusoes/s')
            elif i==2:
                ax.plot(ts,[numero(w['erros_percentual']) for w in j],'.-',color='#b63d45',label=f'Falhas no bruto: {falhas}/{total}')
                ax.set_ylabel('Falhas (%)');ax.ticklabel_format(axis='y',style='sci',scilimits=(-3,3),useOffset=False)
            elif i==3:
                for k,label in [('desejadas','Desejadas'),('prontas','Prontas')]:ax.step([o['monotonico_s']-d['origem'] for o in obs],[np.nan if o.get('erro') else o.get(k,np.nan) for o in obs],where='post',label=label)
                pontos=[];t=0
                for e in m['etapas']:
                    pontos.extend([(t,e['concorrencia_por_api']),(t+e['duracao_s'],e['concorrencia_por_api'])]);t+=e['duracao_s']
                ax.plot([p[0] for p in pontos],[p[1] for p in pontos],color='gray',ls=':',label='Trabalhadores');ax.set_ylabel('Quantidade')
            elif i==4:
                if origem['cenario']=='hpa':
                    xs=[o['monotonico_s']-d['origem'] for o in obs]
                    cpu=[next((v['resource'].get('current',{}).get('averageUtilization') for v in (o.get('hpa') or {}).get('currentMetrics',[]) if v.get('resource',{}).get('name')=='cpu'),None) if not o.get('erro') else None for o in obs]
                    ax.plot(xs,[numero(v) for v in cpu],'.-',label='CPU media / request')
                    alvo=next((v['resource'].get('target',{}).get('averageUtilization') for v in d.get('hpa_config',{}).get('spec',{}).get('metrics',[]) if v.get('resource',{}).get('name')=='cpu'),None)
                    if alvo is not None:ax.axhline(alvo,color='gray',ls=':',label=f'Alvo {alvo}%')
                    ax.set_ylabel('CPU (% request)')
                else:
                    for v in sorted({r.get('versao') for r in d['http'] if r.get('versao')}):
                        taxas=[sum(r.get('versao')==v and w['inicio_s']<=float(r['fim_s'])<w['fim_s'] for r in d['http'])/(w['fim_s']-w['inicio_s']) for w in j]
                        ax.plot(ts,[np.nan if w['inicio_s']>=graficos.fim_envios(m) and w['total']==0 else taxa for w,taxa in zip(j,taxas)],'.-',label=v)
                    ax.set_ylabel('Conclusoes/s\npor versao')
            else:
                for app,label in [('api-alagamento','API'),('banco','Banco'),('aps-gateway','Gateway')]:
                    vs=[]
                    for w in j:
                        valores=[float(r['cpu_m']) for r in d['recursos'] if not r.get('erro') and r.get('cpu_m') not in ['',None] and r['pod'].startswith(app+'-') and w['inicio_s']<=float(r['tempo_s'])<w['fim_s']]
                        vs.append(float(np.mean(valores)) if valores else np.nan)
                    ax.plot(ts,vs,'.-',label=label)
                ax.set_ylabel('CPU media por\ncontainer (m)')
            if d.get('aquecimento_analise_s'):ax.axvspan(0,d['aquecimento_analise_s'],color='gray',alpha=.16)
            t=0
            for e in m['etapas']:
                fim=t+e['duracao_s']
                if e['concorrencia_por_api']==0:ax.axvspan(t,min(fim,duracao),color='#e5d9b8',alpha=.3)
                if e.get('aquecimento_s'):ax.axvspan(t,min(t+e['aquecimento_s'],duracao),color='gray',alpha=.16)
                t=fim
            for e in d['eventos']:
                if e['evento'] in ['inicio_acao','substituto_pronto','rollout_pronto']:
                    ax.axvline(e['monotonico_s']-d['origem'],ls='--',color='black',lw=.8,alpha=.6)
            if origem['cenario']=='hpa':
                from analisar_etapa5 import hpa_tempos
                tempos=hpa_tempos(d,limite_ms)
                for chave,cor in [('primeira_decisao_s','#8b4db6'),('primeiros_novos_prontos_s','#238b45')]:
                    if tempos[chave] is not None:ax.axvline(tempos[chave],ls='--',color=cor,lw=1,label=chave.replace('_s','').replace('_',' ') if i==3 else None)
            fim=graficos.fim_envios(m)
            if fim<duracao:ax.axvline(fim,color='gray',ls=':',label='Fim de novos envios' if i==1 else None)
            ax.grid(alpha=.2);ax.set_xlim(0,max(1,duracao));ax.set_ylim(bottom=0)
            handles,labels=ax.get_legend_handles_labels()
            if handles:ax.legend(fontsize=8,loc='upper left',ncol=2)
        fig,axs=self.plt.subplots(6,1,figsize=(11.7,14),sharex=True,layout='constrained')
        fig.suptitle(titulo+'\n'+detalhe,fontsize=12)
        for i,ax in enumerate(axs):desenhar(ax,i)
        axs[-1].set_xlabel('Segundos desde o inicio da carga; faixas bege: sem novos envios')
        self.salvar(fig,nome)
        for i,painel in enumerate(['latencia','vazao','erros','replicas','hpa-ou-versoes','cpu']):
            fig,ax=self.plt.subplots(figsize=(11.7,5),layout='constrained')
            fig.suptitle(titulo+'\n'+detalhe,fontsize=12);desenhar(ax,i)
            ax.set_xlabel('Segundos desde o inicio da carga')
            self.salvar(fig,nome+'-'+painel,pdf=False)

    def comparacoes(self,linhas,sinteses):
        if not self.habilitado:return
        grupos=[('base',[s for s in sinteses if s['cenario']=='base'],'trabalhadores','Trabalhadores'),
                ('escala-manual',[s for s in sinteses if s['cenario'].startswith('manual-')],None,'Replicas'),
                ('cache',[s for s in sinteses if s['cenario'] in ['sem-cache','com-cache']],None,'Modo')]
        for nome,ss,chave,label in grupos:
            if not ss:continue
            ss=sorted(ss,key=lambda s:s['trabalhadores'] if nome=='base' else int(s['cenario'].split('-')[-1]) if nome=='escala-manual' else s['cenario'],reverse=nome=='cache')
            campos=[('sucessos_por_s','Sucessos/s'),('p95_ms','P95 por execucao (ms)'),('erros_percentual','Falhas na janela (%)')]
            if nome=='escala-manual':campos.append(('ganho_medido','Ganho pareado sobre 1 replica'))
            for campo,titulo in campos:
                fig,ax=self.plt.subplots(figsize=(10,5.5),layout='constrained')
                xs=list(range(len(ss)))
                for rep in sorted({r['repeticao'] for r in linhas}):
                    ys=[next((r[campo] for r in linhas if r['repeticao']==rep and r['cenario']==s['cenario'] and r['trabalhadores']==s['trabalhadores']),None) for s in ss]
                    ax.plot(xs,[v if v is not None else np.nan for v in ys],'.--',alpha=.55,label=f'Repeticao {rep}')
                vs=[s['variacao'][campo] for s in ss];ys=[v['mediana'] if v['mediana'] is not None else np.nan for v in vs]
                low=[v['mediana']-v['minimo'] if v['mediana'] is not None else np.nan for v in vs];high=[v['maximo']-v['mediana'] if v['mediana'] is not None else np.nan for v in vs]
                if any(np.isfinite(v) for v in ys):ax.errorbar(xs,ys,yerr=[low,high],fmt='o-',color='black',capsize=5,label='Mediana e faixa min-max (nao e IC)')
                else:ax.text(.5,.5,'Metrica indisponivel: faltam amostras ou referencia',ha='center',transform=ax.transAxes)
                if campo=='ganho_medido':ax.plot(xs,[int(s['cenario'].split('-')[-1]) for s in ss],':',color='gray',label='Ideal de Amdahl com s=0')
                labels=[str(s['trabalhadores']) if nome=='base' else s['cenario'].split('-')[-1] if nome=='escala-manual' else s['cenario'] for s in ss]
                ax.set_xticks(xs,labels=[v+f"\n(n={s['variacao'][campo]['n']})" for v,s in zip(labels,ss)])
                ax.set_xlabel(label);ax.set_ylabel(titulo);ax.grid(alpha=.2);ax.set_ylim(bottom=0);ax.legend(fontsize=8)
                fig.suptitle(f'{self.rotulo} | {nome} | {titulo}',fontsize=13)
                self.salvar(fig,nome+'-'+campo)

    def fechar(self):
        if self.pdf:self.pdf.close()
