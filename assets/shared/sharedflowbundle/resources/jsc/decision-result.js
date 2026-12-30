context.setVariable('risk.action', 'unavailable');
var status = String(context.getVariable('risk.inbound.status.code') || 'none');
context.setVariable('risk.diagnostic', /^\d{3}$/.test(status) ? 'upstream-' + status : 'no-response');
try {
 if (status !== '200') throw new Error('upstream status');
 context.setVariable('risk.diagnostic', 'invalid-response');
 var response = JSON.parse(context.getVariable('risk.inbound.content') || '{}');
 if (response.prompt_feedback || response.promptFeedback) {
  context.setVariable('risk.diagnostic', 'prompt-feedback');
  throw new Error('feedback');
 }
 var ids = ["distillation", "training_data", "reasoning", "system_extraction", "bulk_annotation"];
 var scores = ids.map(function(id) {
  var entry = response.answers[id];
  if (!entry || entry.type !== 'noul' || typeof entry.noul !== 'number' || !isFinite(entry.noul) || entry.noul < 0 || entry.noul > 1) throw new Error('invalid score');
  return entry.noul;
 });
 context.setVariable('risk.scores',scores.join('|'));
 var maximum = Math.max.apply(null, scores);
 var action = 'allow';
 if (maximum >= 0.80) {
  action = 'block';
 } else if (maximum >= 0.40) {
  action = 'review';
 }
 context.setVariable('risk.action', action);
 context.setVariable('risk.probe', scores.map(function(score) {return score >= 0.80 ? 'yes' : (score >= 0.40 ? 'undecided' : 'no');}).join('|'));
} catch (e) {}
