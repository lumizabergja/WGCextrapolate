from pathlib import Path
path = Path('fg/source/v117_extrapolation.h')
source = path.read_text()
start_marker = 'static constexpr char shader[]=R"HLSL('
end_marker = ')HLSL";'
assert source.count(start_marker) == 1
start = source.index(start_marker) + len(start_marker)
end = source.index(end_marker, start)
assert 'float confidence=' in source[start:end]
path.write_text(source[:start]+'\n'+Path('Prediction.hlsl').read_text()+source[end:])
