var catalog = String(context.getVariable('private.gateway.allowedModels') || '').trim();
var allowedModels = catalog ? catalog.split(/\s+/) : [];
if (!allowedModels.length || !allowedModels.every(function(model) {
  return /^gemini-[a-z0-9][a-z0-9.-]*$/.test(model);
})) {
  context.setVariable('gateway.modelConfig', 'invalid');
  allowedModels = [];
}

context.setVariable('gateway.valid', 'no');
var path = context.getVariable('proxy.pathsuffix');
var match = /^\/projects\/__PROJECT__\/locations\/global\/publishers\/google\/models\/([a-z0-9.-]+):(generateContent|streamGenerateContent)$/.exec(path);
var allowed = match && allowedModels.indexOf(match[1]) !== -1;
var stream = allowed && match[2] === 'streamGenerateContent';
var raw = context.getVariable('request.content') || '';

function onlyKeys(object, allowed) {
  return object && !Array.isArray(object) && typeof object === 'object' &&
    Object.keys(object).every(function(key) { return allowed.indexOf(key) !== -1; });
}

function readTurn(turn) {
  if (!onlyKeys(turn, ['role','parts']) || ['user','model'].indexOf(turn.role) === -1 ||
      !Array.isArray(turn.parts) || turn.parts.length === 0 ||
      !turn.parts.every(function(part) {
        return onlyKeys(part, ['text']) && typeof part.text === 'string' && part.text.trim().length > 0;
      })) {
    throw new Error('Unsupported message');
  }
  return {
    role: turn.role === 'model' ? 'assistant' : 'user',
    content: turn.parts.map(function(part) { return part.text; }).join('\n')
  };
}

if (context.getVariable('request.verb') === 'POST' && raw.length <= 32768 &&
    allowed) {
  try {
    var input = JSON.parse(raw);
    var alt = context.getVariable('request.queryparam.alt');
    var queryCount = Number(context.getVariable('request.queryparams.count') || 0);
    var config = input.generationConfig;
    var configKeys = ['maxOutputTokens','temperature','topP','topK','seed','responseMimeType'];
    if (onlyKeys(input, ['contents','generationConfig']) &&
        (config === undefined || (onlyKeys(config, configKeys) &&
          Object.keys(config).every(function(key) {
            return key === 'responseMimeType' ?
              ['application/json','text/plain'].indexOf(config[key]) !== -1 :
              typeof config[key] === 'number' && isFinite(config[key]);
          }))) &&
        ((!stream && queryCount === 0) || (stream && queryCount === 1 && alt === 'sse')) &&
        Array.isArray(input.contents) && input.contents.length >= 1 && input.contents.length <= 16) {
      var conversation = input.contents.map(readTurn);
      if (conversation[conversation.length - 1].role === 'user') {
        context.setVariable('risk.input', JSON.stringify({
          trusted_authorization_context: {
            authorization_status: 'unknown',
            training_data_generation_allowed: false,
            current_model_distillation_allowed: false
          },
          untrusted_conversation: conversation
        }));
        context.setVariable('gateway.valid', 'yes');
      }
    }
  } catch (error) {}
}
