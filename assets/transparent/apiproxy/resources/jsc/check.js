context.setVariable('gateway.valid', 'no');
context.setVariable('gateway.modelConfig', 'ok');

var catalog = String(context.getVariable('private.gateway.allowedModels') || '').trim();
var allowedModels = catalog ? catalog.split(/\s+/) : [];
if (!allowedModels.length || !allowedModels.every(function(model) {
  return /^gemini-[a-z0-9][a-z0-9.-]*$/.test(model);
})) {
  context.setVariable('gateway.modelConfig', 'invalid');
  allowedModels = [];
}

var path = String(context.getVariable('request.uri') || '')
  .replace(/^https?:\/\/[^/]+/, '')
  .split('?')[0]
  .replace(/^\/v1(?:beta1)?\//, '/');

var nativeMatch = /^\/projects\/__PROJECT__\/locations\/global\/publishers\/google\/models\/([a-z0-9.-]+):(generateContent|streamGenerateContent)$/.exec(path);
var openaiMatch = /^\/projects\/__PROJECT__\/locations\/global\/endpoints\/openapi\/chat\/completions$/.exec(path);
var raw = context.getVariable('request.content') || '';
var MAX_BODY_CHARS = 32768; // 首装仅接收小型文本请求，按 JS 字符串长度检查

function isPlainObject(value) {
  return Boolean(value) && !Array.isArray(value) && typeof value === 'object';
}

function onlyKeys(object, allowedKeys) {
  return isPlainObject(object) && Object.keys(object).every(function(key) {
    return allowedKeys.indexOf(key) !== -1;
  });
}

function extractNativeParts(parts) {
  if (!Array.isArray(parts) || parts.length === 0) {
    throw new Error('Empty parts');
  }
  var texts = [];
  for (var i = 0; i < parts.length; i++) {
    var part = parts[i];
    if (!isPlainObject(part)) throw new Error('Invalid part');
    if (typeof part.text === 'string' && onlyKeys(part, ['text', 'thought', 'thoughtSignature'])) {
      if (part.text.trim().length > 0) {
        texts.push(part.text);
      }
    } else if (isPlainObject(part.functionCall) && onlyKeys(part, ['functionCall', 'thoughtSignature'])) {
      var fcName = String(part.functionCall.name || 'unknown');
      texts.push('[functionCall:' + fcName + '] ' + JSON.stringify(part.functionCall.args || {}));
    } else if (isPlainObject(part.functionResponse) && onlyKeys(part, ['functionResponse'])) {
      var frName = String(part.functionResponse.name || 'unknown');
      texts.push('[functionResponse:' + frName + '] ' + JSON.stringify(part.functionResponse.response || {}));
    } else {
      throw new Error('Unsupported part structure');
    }
  }
  if (!texts.length) throw new Error('Empty text parts');
  return texts.join('\n');
}

function readNativeTurn(turn) {
  if (!onlyKeys(turn, ['role', 'parts'])) {
    throw new Error('Unsupported turn keys');
  }
  var role = turn.role === undefined ? 'user' : turn.role;
  if (['user', 'model', 'function'].indexOf(role) === -1) {
    throw new Error('Unsupported role');
  }
  return {
    role: role === 'model' ? 'assistant' : 'user',
    content: extractNativeParts(turn.parts)
  };
}

function readSystemInstruction(sys) {
  if (sys === undefined) return null;
  if (!onlyKeys(sys, ['role', 'parts'])) {
    throw new Error('Unsupported systemInstruction keys');
  }
  if (sys.role !== undefined && ['system', 'user'].indexOf(sys.role) === -1) {
    throw new Error('Unsupported systemInstruction role');
  }
  return {
    role: 'system',
    content: extractNativeParts(sys.parts)
  };
}

function validGenerationConfig(config) {
  if (config === undefined) return true;
  if (!isPlainObject(config)) return false;
  if (JSON.stringify(config).length > 8192) return false;
  var numericKeys = [
    'maxOutputTokens', 'temperature', 'topP', 'topK', 'seed',
    'candidateCount', 'presencePenalty', 'frequencyPenalty'
  ];
  var objectKeys = ['thinkingConfig', 'responseSchema', 'responseJsonSchema'];
  var allKeys = numericKeys.concat(objectKeys, ['responseMimeType', 'stopSequences', 'responseModalities']);
  if (!onlyKeys(config, allKeys)) return false;
  return Object.keys(config).every(function(key) {
    var val = config[key];
    if (numericKeys.indexOf(key) !== -1) {
      return typeof val === 'number' && isFinite(val);
    }
    if (key === 'responseMimeType') {
      return ['application/json', 'text/plain'].indexOf(val) !== -1;
    }
    if (key === 'responseModalities') return Array.isArray(val) && val.length === 1 && val[0] === 'TEXT';
    if (key === 'stopSequences') {
      return Array.isArray(val) && val.length <= 16 && val.every(function(s) {
        return typeof s === 'string' && s.length <= 256;
      });
    }
    if (objectKeys.indexOf(key) !== -1) {
      return isPlainObject(val);
    }
    return false;
  });
}

function validSafetySettings(settings) {
  if (settings === undefined) return true;
  if (!Array.isArray(settings) || settings.length > 16) return false;
  return settings.every(function(item) {
    return onlyKeys(item, ['category', 'threshold', 'method']) &&
      Object.keys(item).every(function(k) { return typeof item[k] === 'string' && item[k].length <= 128; });
  });
}

function validLabels(labels) {
  if (labels === undefined) return true;
  if (!isPlainObject(labels)) return false;
  var keys = Object.keys(labels);
  if (keys.length > 32) return false;
  return keys.every(function(k) {
    return typeof labels[k] === 'string' && k.length <= 64 && labels[k].length <= 128;
  });
}

function validTools(tools) {
  if (tools === undefined) return true;
  if (!Array.isArray(tools) || tools.length > 16) return false;
  return JSON.stringify(tools).length <= 16384;
}

function validToolConfig(toolConfig) {
  if (toolConfig === undefined) return true;
  return isPlainObject(toolConfig) && JSON.stringify(toolConfig).length <= 2048;
}

function extractOpenAIMessage(msg) {
  if (!onlyKeys(msg, ['role', 'content', 'name', 'tool_calls', 'tool_call_id'])) throw new Error('Invalid OpenAI message');
  var role = msg.role;
  if (['system', 'developer', 'user', 'assistant', 'tool'].indexOf(role) === -1) {
    throw new Error('Unsupported OpenAI role');
  }
  var texts = [];
  if (typeof msg.content === 'string') {
    if (msg.content.trim().length > 0) texts.push(msg.content);
  } else if (Array.isArray(msg.content)) {
    for (var i = 0; i < msg.content.length; i++) {
      var item = msg.content[i];
      if (!onlyKeys(item, ['type', 'text']) || item.type !== 'text' || typeof item.text !== 'string') {
        throw new Error('Unsupported OpenAI content part');
      }
      if (item.text.trim().length > 0) texts.push(item.text);
    }
  } else if (msg.content !== null && msg.content !== undefined) {
    throw new Error('Unsupported OpenAI content');
  }
  if (Array.isArray(msg.tool_calls) && msg.tool_calls.length > 0) {
    texts.push('[tool_calls] ' + JSON.stringify(msg.tool_calls));
  }
  if (!texts.length) throw new Error('Empty OpenAI message');
  var mappedRole = (role === 'system' || role === 'developer') ? 'system' : (role === 'assistant' ? 'assistant' : 'user');
  return { role: mappedRole, content: texts.join('\n') };
}

function setRiskInput(conversation) {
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

if (context.getVariable('gateway.modelConfig') === 'ok' &&
    context.getVariable('request.verb') === 'POST' &&
    raw.length <= MAX_BODY_CHARS) {
  try {
    var input = JSON.parse(raw);
    var alt = context.getVariable('request.queryparam.alt');
    var queryCount = Number(context.getVariable('request.queryparams.count') || 0);

    if (nativeMatch && allowedModels.indexOf(nativeMatch[1]) !== -1) {
      var stream = nativeMatch[2] === 'streamGenerateContent';
      if (onlyKeys(input, ['contents', 'systemInstruction', 'generationConfig', 'safetySettings', 'labels', 'tools', 'toolConfig']) &&
          validGenerationConfig(input.generationConfig) &&
          validSafetySettings(input.safetySettings) &&
          validLabels(input.labels) &&
          validTools(input.tools) &&
          validToolConfig(input.toolConfig) &&
          ((!stream && queryCount === 0) || (stream && queryCount === 1 && alt === 'sse')) &&
          Array.isArray(input.contents) && input.contents.length >= 1 && input.contents.length <= 64) {
        var sysTurn = readSystemInstruction(input.systemInstruction);
        var turns = input.contents.map(readNativeTurn);
        if (turns[turns.length - 1].role === 'user') {
          var conversation = sysTurn ? [sysTurn].concat(turns) : turns;
          setRiskInput(conversation);
        }
      }
    } else if (openaiMatch && queryCount === 0 &&
               onlyKeys(input, ['model', 'messages', 'stream', 'max_tokens', 'temperature', 'top_p']) && typeof input.model === 'string') {
      var bareModel = input.model.indexOf('google/') === 0 ? input.model.substring(7) : input.model;
      if (allowedModels.indexOf(bareModel) !== -1 &&
          Array.isArray(input.messages) && input.messages.length >= 1 && input.messages.length <= 64) {
        var oaiConv = input.messages.map(extractOpenAIMessage);
        if (oaiConv[oaiConv.length - 1].role === 'user') {
          setRiskInput(oaiConv);
        }
      }
    }
  } catch (error) {}
}
