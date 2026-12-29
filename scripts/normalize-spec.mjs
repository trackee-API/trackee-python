/** Normalize Fastify's nullable type arrays for the OpenAPI 3.0 generator. */
export function normalizeSpec(specification) {
  const result = structuredClone(specification);
  function visit(value) {
    if (!value || typeof value !== 'object') return;
    if (Array.isArray(value)) {
      value.forEach(visit);
      return;
    }
    // Fastify also represents nullable fields as a union with a null schema.
    const variants = value['anyOf'];
    if (Array.isArray(variants) && variants.length === 2 && variants[1]?.type === 'null') {
      delete value['anyOf'];
      Object.assign(value, variants[0], { nullable: true });
    }
    // Pydantic cannot apply string patterns after parsing UUID and datetime objects.
    if (['uuid', 'date-time'].includes(value.format)) delete value.pattern;
    if (Array.isArray(value.type)) {
      const types = value.type;
      const nonNull = types.filter((type) => type !== 'null');
      if (types.length !== 2 || nonNull.length !== 1 || !types.includes('null')) {
        throw new Error(`Unsupported schema type array: ${JSON.stringify(types)}`);
      }
      value.type = nonNull[0];
      value.nullable = true;
    }
    Object.values(value).forEach(visit);
  }
  if (result.openapi?.startsWith('3.0.')) visit(result);
  return result;
}
