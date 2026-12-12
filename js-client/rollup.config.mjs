import { fileURLToPath } from 'node:url';
import commonjs from '@rollup/plugin-commonjs';
import { nodeResolve } from '@rollup/plugin-node-resolve';
import { terser } from 'rollup-plugin-terser';

export default {
  input: 'src/client.js',
  output: {
    file: 'dist/index.js',
    format: 'esm',
    sourcemap: true
  },
  external: ['./sqlite3-node.mjs', './sqlite3.mjs', 'node:fs/promises'],
  plugins: [
    {
      name: 'ninjal-comparison-ids',
      transform(code, id) {
        if (id !== fileURLToPath(new URL('../references/ninjal-comparisons.json', import.meta.url))) return null;
        return { code: 'export default ' + JSON.stringify(JSON.parse(code)), map: null };
      }
    },
    nodeResolve({ preferBuiltins: true }),
    commonjs(),
    terser()
  ]
};
