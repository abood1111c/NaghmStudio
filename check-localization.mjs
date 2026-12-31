import ts from 'typescript';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const appPath = resolve('src/App.tsx');
const sourceText = readFileSync(appPath, 'utf8');
const source = ts.createSourceFile(appPath, sourceText, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);

function unwrap(node) {
  let current = node;
  while (current && (
    ts.isAsExpression(current) ||
    ts.isSatisfiesExpression(current) ||
    ts.isParenthesizedExpression(current) ||
    ts.isTypeAssertionExpression(current)
  )) current = current.expression;
  return current;
}

function propertyName(node) {
  if (!node) return undefined;
  if (ts.isIdentifier(node) || ts.isStringLiteral(node) || ts.isNumericLiteral(node)) return node.text;
  return undefined;
}

let stringsInitializer;
function findStrings(node) {
  if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.name.text === 'STRINGS') {
    stringsInitializer = unwrap(node.initializer);
  }
  ts.forEachChild(node, findStrings);
}
findStrings(source);

if (!stringsInitializer || !ts.isObjectLiteralExpression(stringsInitializer)) {
  throw new Error('Could not locate the STRINGS locale dictionary in src/App.tsx.');
}

const locales = new Map();
for (const entry of stringsInitializer.properties) {
  if (!ts.isPropertyAssignment(entry)) continue;
  const localeName = propertyName(entry.name);
  const value = unwrap(entry.initializer);
  if (!localeName || !ts.isObjectLiteralExpression(value)) continue;
  const keys = [];
  for (const item of value.properties) {
    const key = propertyName(item.name);
    if (key) keys.push(key);
  }
  if (new Set(keys).size !== keys.length) {
    throw new Error(`Duplicate translation keys found in locale '${localeName}'.`);
  }
  locales.set(localeName, new Set(keys));
}

const english = locales.get('en');
const arabic = locales.get('ar');
if (!english || !arabic) throw new Error('Both English (en) and Arabic (ar) dictionaries are required.');
const missingArabic = [...english].filter((key) => !arabic.has(key));
const missingEnglish = [...arabic].filter((key) => !english.has(key));
if (missingArabic.length || missingEnglish.length) {
  throw new Error(`Locale dictionaries do not match. Missing Arabic: ${missingArabic.join(', ') || 'none'}; missing English: ${missingEnglish.join(', ') || 'none'}`);
}

const usedTranslationKeys = new Set();
function findTranslationReferences(node) {
  if (ts.isPropertyAccessExpression(node) && ts.isIdentifier(node.expression) && node.expression.text === 't') {
    usedTranslationKeys.add(node.name.text);
  }
  ts.forEachChild(node, findTranslationReferences);
}
findTranslationReferences(source);
const missingReferences = [...usedTranslationKeys].filter((key) => !english.has(key));
if (missingReferences.length) {
  throw new Error(`UI references translation keys that are not defined: ${missingReferences.join(', ')}`);
}

const diagnostics = source.parseDiagnostics;
if (diagnostics.length) {
  throw new Error(diagnostics.map((item) => ts.flattenDiagnosticMessageText(item.messageText, '\n')).join('\n'));
}

console.log(`Localization OK: ${english.size} matching keys in en/ar; ${usedTranslationKeys.size} UI translation references resolved.`);
