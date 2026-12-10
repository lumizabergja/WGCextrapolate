from pathlib import Path
import onnx
import onnxruntime as ort
import numpy as np
p = Path("fg/ai-runtime/ai-depth.onnx")
model = onnx.load(str(p))
assert len(model.graph.input) == 1 and len(model.graph.output) == 1
shape = (1, 3, 252, 336)
dims = model.graph.input[0].type.tensor_type.shape.dim
assert len(dims) == 4
for d, value in zip(dims, shape):
    assert not d.HasField("dim_value") or d.dim_value == value
    d.dim_value = value
count = 0
for node in model.graph.node:
    if node.op_type != "Reshape" or node.domain not in ("", "ai.onnx"):
        continue
    for attr in node.attribute:
        if attr.name == "allowzero" and attr.i == 1:
            attr.i = 0
            count += 1
# The dense vision network uses positive spatial/token extents. Validate
# the specialized graph against the untouched export before packaging.
model = onnx.shape_inference.infer_shapes(model)
onnx.checker.check_model(model)
out = p.with_name("ai-depth-dml-fixed.onnx")
onnx.save(model, str(out))
opts = ort.SessionOptions()
opts.intra_op_num_threads = 2
opts.inter_op_num_threads = 1
opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
original = ort.InferenceSession(str(p), sess_options=opts, providers=["CPUExecutionProvider"])
patched = ort.InferenceSession(str(out), sess_options=opts, providers=["CPUExecutionProvider"])
assert patched.get_inputs()[0].shape == list(shape)
rng = np.random.default_rng(5060)
for sample in (np.zeros(shape, dtype=np.float32), rng.uniform(-2, 2, shape).astype(np.float32)):
    expected = original.run(None, {original.get_inputs()[0].name: sample})[0]
    actual = patched.run(None, {patched.get_inputs()[0].name: sample})[0]
    assert np.isfinite(expected).all() and np.isfinite(actual).all()
    np.testing.assert_allclose(actual, expected, rtol=1e-4, atol=1e-4)
del original, patched
out.replace(p)
print(f"Fixed input {shape}; normalized {count} Reshape attributes; CPU equivalence passed")