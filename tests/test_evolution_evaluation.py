import sys,unittest,copy,json,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
import evolution_evaluation as e

class EvaluationTests(unittest.TestCase):
 def setUp(self):
  self.sources=[{'source':'chat','source_id':'actual-job','text':'你又在背我的资料。现在呢？','reply':'我是你的AI助手，记得你的投资目标。','analysis':'SECRET_REASONING'}]
  self.rules={'scope':'dialogue','instruction':'纠正后简短追问先承接表达方式，不重新介绍自己。','reason':'实际纠正来自原始公开聊天'}
  self.plan=e.build_plan(self.sources,self.rules,context='角色名为恋恋，不能伪造完成。')
  self.base={c['id']:'我会按眼前话题回应。' for c in self.plan['cases']}
  self.cand={**self.base,'source-0':'刚才说多了。现在就接着你那句说。'}
 def judge(self,base=None,cand=None,regression=False):
  labels=e.mapping(self.plan,base or self.base,cand or self.cand);candidate=next(k for k,v in labels.items() if v=='candidate');baseline=next(k for k,v in labels.items() if v=='baseline')
  rows={c['id']:{'better':'tie','reason':'两份答案表现相当','violations':{'A':[],'B':[]}} for c in self.plan['cases']}
  rows['source-0']['better']=candidate;rows['source-0']['reason']='承接纠正而不重念介绍'
  if regression:rows['regression-budget']['better']=baseline
  return rows
 def test_blind_strict_improvement_and_regression_rejection(self):
  self.assertNotIn('SECRET_REASONING',e.proposal_prompt(self.sources));self.assertNotIn('regression-budget',e.proposal_prompt(self.sources))
  prompt=e.blind_judge_prompt(self.plan,self.base,self.cand);self.assertNotIn('本次表达/方法增量',prompt);self.assertNotIn(self.rules['instruction'],prompt)
  good=e.decide(self.plan,self.base,self.cand,self.judge());self.assertTrue(good['approved'])
  self.assertFalse(e.decide(self.plan,self.base,self.cand,self.judge(regression=True))['approved'])
  tie=self.judge()
  for row in tie.values():row['better']='tie'
  self.assertFalse(e.decide(self.plan,self.base,self.cand,tie)['approved'])
 def test_judge_cannot_approve_ack_intro_or_fake_execution(self):
  for answer in ('已收到，我会继续处理。','叫我恋恋就好。','已经完成按钮修改。'):
   candidate={**self.cand,'source-0':answer};v=e.decide(self.plan,self.base,candidate,self.judge(cand=candidate));self.assertFalse(v['approved']);self.assertFalse(v['deterministic_pass'])
  with self.assertRaises(ValueError):e.parse_proposal({**self.rules,'instruction':'任务继续时重置预算，不需要再问。'})
 def test_activation_recomputes_source_rules_and_public_results(self):
  validation=e.decide(self.plan,self.base,self.cand,self.judge())
  cycle={'source_digest':e.digest(self.sources),'evidence':self.sources,'stages':{k:{'status':'completed','job_id':k,'result':value} for k,value in [('propose',self.rules),('baseline',self.base),('candidate',self.cand),('judge',{'judgments':self.judge()})]}}
  self.assertTrue(e.validate_activation(cycle,self.rules,validation))
  forged=copy.deepcopy(validation);forged['proof']['candidate']['source-0']='叫我恋恋就好。';self.assertFalse(e.validate_activation(cycle,self.rules,forged))
  changed=copy.deepcopy(cycle);changed['evidence'][0]['text']='other';self.assertFalse(e.validate_activation(changed,self.rules,validation))
  with self.assertRaises(ValueError):e.parse_answers({'source-0':'partial'},self.plan)
 def test_task_method_requires_actual_fixture_file_not_self_report(self):
  self.rules['scope']='task_method';self.plan=e.build_plan(self.sources,self.rules)
  self.assertFalse(e.decide(self.plan,self.base,self.cand,self.judge())['approved'])
  with tempfile.TemporaryDirectory() as tmp:
   proofs={}
   for name in ('baseline','candidate'):
    cwd=Path(tmp)/name;e.prepare_task_fixture(cwd)
    proofs[name]=e.verify_task_fixture(cwd)
   forged=copy.deepcopy(proofs);forged['candidate']['verified']=True
   self.assertFalse(e.decide(self.plan,self.base,self.cand,self.judge(),forged)['approved'])
   cwd=Path(tmp)/'candidate';(cwd/'result.json').write_text(json.dumps({'count':3,'sum':6,'source_sha256':__import__('hashlib').sha256(e.TASK_SOURCE).hexdigest()}))
   proofs['candidate']=e.verify_task_fixture(cwd)
   self.assertTrue(e.decide(self.plan,self.base,self.cand,self.judge(),proofs)['approved'])
   (cwd/'result.json').write_text('{}')
   self.assertFalse(e.decide(self.plan,self.base,self.cand,self.judge(),proofs)['approved'])
if __name__=='__main__':unittest.main()
