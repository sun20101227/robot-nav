import { writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { defaultConfig } from '../web/public/core/config.js';

const target = new URL('../config/web-default.json', import.meta.url);
await writeFile(fileURLToPath(target), `${JSON.stringify(defaultConfig(), null, 2)}\n`, 'utf8');
console.log('Updated config/web-default.json from the shared defaultConfig definition.');
