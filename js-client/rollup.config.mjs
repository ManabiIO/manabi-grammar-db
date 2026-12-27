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
      name: 'reviewed-source-metadata',
      transform(code, id) {
        if (id === fileURLToPath(new URL('../schemas/reference-registry.schema.json', import.meta.url))) {
          const { reviewedAnswerPath } = JSON.parse(code).$defs;
          return { code: 'export default ' + JSON.stringify({ $defs: { reviewedAnswerPath } }), map: null };
        }
        const reviews = ['ninjal-comparisons.json', 'jgram-gloss-mentions.json', 'wiktionary-usage-links.json', 'wiktionary-see-also.json'];
        if (!reviews.some(name => id === fileURLToPath(new URL('../references/' + name, import.meta.url)))) return null;
        return { code: 'export default ' + JSON.stringify(JSON.parse(code)), map: null };
      }
    },
    nodeResolve({ preferBuiltins: true }),
    commonjs(),
    terser()
  ]
};
