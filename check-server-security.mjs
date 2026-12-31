import ts from 'typescript';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const serverPath = resolve('server.ts');
const text = readFileSync(serverPath, 'utf8');
const source = ts.createSourceFile(serverPath, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS);
const publicRoutes = new Set(['/api/health', '/api/engines/public', '/api/audio']);
const routeMethods = new Set(['get', 'post', 'put', 'patch', 'delete']);
const failures = [];
let checked = 0;

function isAppRoute(node) {
  return ts.isCallExpression(node)
    && ts.isPropertyAccessExpression(node.expression)
    && ts.isIdentifier(node.expression.expression)
    && node.expression.expression.text === 'app'
    && routeMethods.has(node.expression.name.text)
    && node.arguments.length >= 2
    && ts.isStringLiteral(node.arguments[0])
    && node.arguments[0].text.startsWith('/api/');
}

function visit(node) {
  if (isAppRoute(node)) {
    const route = node.arguments[0].text;
    const method = node.expression.name.text;
    const middleware = node.arguments.slice(1, -1);
    const middlewareText = middleware.map((item) => item.getText(source));
    checked += 1;

    if (publicRoutes.has(route)) {
      if (middlewareText.some((item) => item.includes('requireAuth'))) {
        failures.push(`${route}: public route unexpectedly contains requireAuth middleware.`);
      }
    } else {
      const authIndex = middlewareText.indexOf('requireAuth');
      if (authIndex < 0) {
        failures.push(`${route}: authenticated API route is missing requireAuth before its handler.`);
      } else {
        const uploadIndexes = middlewareText
          .map((item, index) => ({ item, index }))
          .filter(({ item }) => /\.single\(|\.array\(|\.fields\(/.test(item))
          .map(({ index }) => index);
        if (uploadIndexes.some((index) => authIndex > index)) {
          failures.push(`${route}: authentication must run before multipart upload middleware.`);
        }
      }
    }

    if (route === '/api/audio') {
      if (!text.slice(node.getStart(source), node.end).includes('verifySongAudioToken')) {
        failures.push(`${route}: token-based audio access verification was not found.`);
      }
    }

    if (method === 'post' && route === '/api/training/datasets') {
      const authIndex = middlewareText.indexOf('requireAuth');
      const adminIndex = middlewareText.indexOf('requireTrainingAdminMiddleware');
      const uploadIndex = middlewareText.findIndex((item) => item.startsWith('trainingUpload.single('));
      const cleanupIndex = middlewareText.indexOf('cleanupTemporaryUpload');
      if (!(authIndex >= 0 && adminIndex > authIndex && uploadIndex > adminIndex && cleanupIndex > uploadIndex)) {
        failures.push(`${route}: required order is authentication → verified operator authorization → upload → cleanup.`);
      }
    }
  }
  ts.forEachChild(node, visit);
}

visit(source);
if (source.parseDiagnostics.length) {
  failures.push(...source.parseDiagnostics.map((item) => ts.flattenDiagnosticMessageText(item.messageText, '\n')));
}
if (checked === 0) failures.push('No API route declarations were discovered.');
if (failures.length) {
  console.error(failures.map((item) => `FAIL ${item}`).join('\n'));
  process.exit(1);
}
console.log(`Server security checks OK: ${checked} API routes inspected; all private routes authenticate before handlers and multipart uploads; the public audio proxy verifies signed tokens; training ZIP authorization precedes upload processing.`);
