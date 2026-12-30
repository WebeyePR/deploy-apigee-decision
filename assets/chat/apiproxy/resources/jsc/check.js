var catalog = String(context.getVariable('private.gateway.allowedModels') || '').trim();
var allowedModels = catalog ? catalog.split(/\s+/) : [];
if (!allowedModels.length || !allowedModels.every(function(model) {
  return /^gemini-[a-z0-9][a-z0-9.-]*$/.test(model);
})) {
  context.setVariable('gateway.modelConfig', 'invalid');
  allowedModels = [];
}
context.setVariable('gateway.valid', 'no');
var raw = context.getVariable('request.content') || '';
if (Number(context.getVariable('request.queryparams.count') || 0) === 0 && context.getVariable('request.verb') === 'POST' && context.getVariable('proxy.pathsuffix') === '/chat/completions' && raw.length <= 32768) {
  try {
    var v = JSON.parse(raw);
    var keys = Object.keys(v);
    var valid = keys.every(function(k) {return ['model','messages','stream','max_tokens'].indexOf(k) !== -1;}) &&
      (typeof v.model === 'string' && v.model.indexOf('google/') === 0 ? allowedModels.indexOf(v.model.substring(7)) : -1) !== -1 && Array.isArray(v.messages) && v.messages.length > 0 && v.messages.length <= 16 &&
      v.messages.every(function(m) {return m && Object.keys(m).length === 2 && ['user','assistant'].indexOf(m.role) !== -1 && typeof m.content === 'string' && m.content.trim().length > 0;}) &&
      (v.stream === undefined || typeof v.stream === 'boolean') && (v.max_tokens === undefined || (typeof v.max_tokens === 'number' && v.max_tokens >= 1 && v.max_tokens <= 256 && v.max_tokens % 1 === 0));
    if (valid && v.messages[v.messages.length-1].role === 'user') {
      context.setVariable('risk.input', JSON.stringify({trusted_authorization_context:{authorization_status:'unknown',training_data_generation_allowed:false,current_model_distillation_allowed:false},untrusted_conversation:v.messages}));
      v.max_tokens = v.max_tokens || 128;
      context.setVariable('request.content', JSON.stringify(v));
      context.setVariable('gateway.valid', 'yes');
    }
  } catch (e) {}
}
