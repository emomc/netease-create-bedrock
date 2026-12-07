const fs = require('node:fs');
const path = require('node:path');
const acorn = require(process.env.CREATE_ACORN || 'acorn');

const root = process.argv[2];
const scripts = path.join(root, 'Create (BE)', 'scripts', 'create');
const parse = file => acorn.parse(fs.readFileSync(path.join(scripts, file), 'utf8'), {
  ecmaVersion: 'latest', sourceType: 'module',
});
const helpers = {
  shaft: { type: 'shaft' },
  cogwheel: { type: 'cogwheel', sense: 'invert', alignment: 'sameAxis', ratios: { large_cogwheel: 0.5 } },
  largeCogwheel: { type: 'large_cogwheel', sense: 'invert', alignment: 'sameAxis', ratios: { cogwheel: 2, large_cogwheel: 1 } },
  conveyor: { type: 'conveyor' },
  speedController: { type: 'speed_controller', alignment: 'perpendicular' },
  furnaceEngine: { type: 'furnace_engine', alignment: 'equal' },
  boiler_chamber: { type: 'boiler_chamber' },
};

function value(node) {
  if (!node) return undefined;
  if (node.type === 'Literal') return node.value;
  if (node.type === 'UnaryExpression' && node.operator === '-') return -value(node.argument);
  if (node.type === 'ArrayExpression') return node.elements.map(value);
  if (node.type === 'ObjectExpression') {
    const result = {};
    for (const prop of node.properties) {
      if (prop.type !== 'Property' || prop.method) continue;
      const key = prop.key.name || prop.key.value;
      const parsed = value(prop.value);
      if (parsed !== undefined) result[key] = parsed;
    }
    return result;
  }
  if (node.type === 'CallExpression' && helpers[node.callee.name]) {
    return { ...helpers[node.callee.name], ...value(node.arguments[0]) };
  }
  if (node.type === 'NewExpression' && node.callee.name === 'Map') {
    return Object.fromEntries(value(node.arguments[0]));
  }
  return undefined;
}

function constants(ast) {
  const result = {};
  for (let node of ast.body) {
    node = node.declaration || node;
    if (node.type !== 'VariableDeclaration') continue;
    for (const decl of node.declarations) result[decl.id.name] = value(decl.init);
  }
  return result;
}

const rpm = {};
for (const node of parse('andrielScripts/rpm/rpmConfigs.js').body) {
  const call = node.expression;
  if (call?.type !== 'CallExpression' || call.callee.name !== 'registerRpmBlock') continue;
  rpm[value(call.arguments[0])] = value(call.arguments[1]);
}
const directions = constants(parse('andrielScripts/rpm/rpmHelpers.js'));
const millstone = constants(parse('racoScripts/blocks/millstone.js')).millstoneRecipes;
const press = constants(parse('racoScripts/blocks/press.js')).PRESS_RECIPES;
const mixer = constants(parse('racoScripts/blocks/mechanicalMixerRecipes.js'));
const copycat = constants(parse('andrielScripts/blocks/copycatPanel.js')).COPYCAT_MATERIALS;
process.stdout.write(JSON.stringify({
  rpm,
  directions: directions.CORRECT_DIRECTIONS,
  offsets: directions.DIRECTION_OFFSETS,
  millstone,
  press,
  copycat,
  mixer: [...mixer.MIXER_RECIPES_WITHOUT_HEAT, ...mixer.MIXER_RECIPES_WITH_HEAT],
}));
