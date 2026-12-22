function dashboard(resume){return signIn('대시보드 로그인',overview,resume===true)}
async function overview(){
 const cycles=await api('/cycles')
 page(me.admin?'전체 평가 현황':'담당 직원 평가 현황')
 button(tools,'새로고침',overview)
 button(tools,'로그아웃',dashboard)
 const pick=field(panel,'자기평가 회차','select')
 for(const c of cycles)pick.add(new Option(c.name+' · '+c.state,c.id,false,c.current))
 const box=el(panel,'div','','overview')
 let seq=0
 async function update(){
  const id=++seq
  const d=await api('/overview',{cycle:Number(pick.value)})
  if(id!==seq)return
  box.replaceChildren()
  tiles(box,[['배정',d.assigned+'명'],['미제출',d.assigned-d.sent+'명'],['검토 대기',d.reviews-d.confirmed+'건'],['평가 확정',d.confirmed+'건']])
  for(const [label,num,den,unit] of [['직원 제출률',d.sent,d.assigned,'명'],['평가 확정률',d.confirmed,d.reviews,'건']]){
   const rate=den?Math.round(num/den*100):0
   const r=el(box,'div','','row')
   el(r,'b',label)
   el(r,'span',den?num+' / '+den+unit+' · '+rate+'%':'집계 대상 없음')
   const meter=el(box,'progress')
   meter.setAttribute('aria-label',label)
   meter.max=100
   meter.value=rate
  }
  const teams=el(box,'details')
  el(teams,'summary','팀별 진행 상황 · '+d.teams.length+'개 팀')
  grid(teams,['팀','제출 인원 / 배정','검토 대기','확정 / 제출 건수'],d.teams.map(t=>[t.team,t.sent+' / '+t.assigned,t.reviews-t.confirmed,t.confirmed+' / '+t.reviews]))
  const links=el(box,'div','','row')
  el(links,'a','자기평가 검토 →').href='/operator'
  el(links,'a','AI 평가 열기 →').href='/ai'
 }
 pick.onchange=()=>update().catch(failed)
 await update()
 aiOverview(panel,me.admin)
}
dashboard(true).catch(failed)
