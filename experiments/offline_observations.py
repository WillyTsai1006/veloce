"""Codex-authored IR observations and offline synthesis, 2026-12-10.

Keys are prefixes of hashes in the label-free packet from experiments.blind.
This module does not import labels; the shared source wrapper inserts the ABI.
"""
from core.schema import Contract, Proposal
from core.semantics import build_ir
from examples.dataset import source_code

OBSERVATIONS = {
    "014cc83cf7": ("stencil", "%s71, %s74 sum three loaded neighbors before quarter-scale %s75; %s76 is an indexed store."),
    "0e135f42ae": ("dot_product", "%s44, %s49 combine into %s21; sum of pairs from two load streams reaches a sole store to %s3."),
    "13021d0e1d": ("stencil", "%s86 and %s89 add shifted loads; %s90 scales the three-point sum by a quarter."),
    "132ceb8609": ("matrix_multiplication", "%s61 and %s69 are inner ordered product accumulations; %s49 indexes an output cell, with strided load indices."),
    "1f771cd9e6": ("dot_product", "%s44 is a product of two loads, %s45 adds it to running sum %s37; %s35 is written once to %s3."),
    "1fbeaa9a7b": ("unknown", "%s23, %s37 and %s49 are modulo-based gathers; output depends on a permuted input index."),
    "232eddea83": ("reduction", "%s14 adds one load to an accumulator, then %s17 reaches a single store directly at %s3."),
    "32f0707d9e": ("elementwise", "%s66 multiplies same-index loads and %s67 adds %s65; each result is stored independently."),
    "47b5f027eb": ("matrix_multiplication", "%s60/%s61 form a product-plus-sum over an inner loop. The second input index includes a dimension stride, and %s49 is an output cell."),
    "4e135f08a8": ("elementwise", "%s66 multiplies same-index input loads, %s67 reuses one input in an addition, and %s68 is a pointwise output."),
    "54ee02a2cf": ("prefix_sum", "Intermediate sums %s24, %s29 and %s34 are stored to successive outputs while carrying the accumulator."),
    "75ec98d99e": ("prefix_sum", "%s32 reads accumulated %s23 and contributes to %s37. Each partial sum is stored; an earlier store is read at %s14."),
    "9c77721c09": ("stencil", "%s65 sums carried neighbors, %s66 applies a constant quarter, and %s67 stores the interior result."),
    "9f5522b5be": ("unknown", "%s26, %s40, %s52 choose a load index based on comparisons, consistent with a data-dependent gather."),
    "a019e416a9": ("prefix_sum", "%s38, %s43, %s48 form a chain of additions with each partial result stored to an indexed output."),
    "c919473471": ("reduction", "%s29, %s35 accumulate a direct input stream and write a scalar to %s3 once."),
    "d4d38560a9": ("matrix_multiplication", "%s9 squares the dimension, while %s63 and %s64 multiply and accumulate two differently indexed streams before a cell store."),
    "da78f3c6ab": ("reduction", "%s39 through %s45 form a sum chain, with a scalar store directly to %s3."),
    "ea0edac6ea": ("elementwise", "%s42 multiplies input vectors and %s44 adds one of those vectors before a contiguous output store."),
    "fc9e6307d1": ("dot_product", "%s20 multiplies two independently loaded input elements and %s12 carries a sum, finalized at %s3."),
}

MATRIX = """for (int i=0; i<n; ++i) {
        int j=0;
        for (; j+3<n; j+=4) {
            float s0=0.f, s1=0.f, s2=0.f, s3=0.f;
            for (int k=0; k<n; ++k) {
                const float x=a[i*n+k];
                const float *row=b+k*n+j;
                s0+=x*row[0]; s1+=x*row[1]; s2+=x*row[2]; s3+=x*row[3];
            }
            out[i*n+j]=s0; out[i*n+j+1]=s1; out[i*n+j+2]=s2; out[i*n+j+3]=s3;
        }
        for (; j<n; ++j) {
            float sum=0.f;
            for(int k=0; k<n; ++k) sum+=a[i*n+k]*b[k*n+j];
            out[i*n+j]=sum;
        }
    }"""

def proposals(operation, language):
    bodies = {
        "matrix_multiplication": (MATRIX, "Four-column register microtile; reuse A, keep k order"),
        "elementwise": ("""int i=0;
    for (;i+3<n;i+=4) {
        out[i]=a[i]*b[i]+b[i]; out[i+1]=a[i+1]*b[i+1]+b[i+1];
        out[i+2]=a[i+2]*b[i+2]+b[i+2]; out[i+3]=a[i+3]*b[i+3]+b[i+3];
    }
    for (;i<n;++i) out[i]=a[i]*b[i]+b[i];""", "Four-way elementwise unroll, preserving strict operations"),
        "reduction": ("""float s=0.f; int i=0;
    for(;i+3<n;i+=4){s+=a[i]; s+=a[i+1]; s+=a[i+2]; s+=a[i+3];}
    for(;i<n;++i)s+=a[i]; out[0]=s;""", "Four-way unroll of a single ordered accumulator"),
        "dot_product": ("""float s=0.f; int i=0;
    for(;i+3<n;i+=4){s+=a[i]*b[i]; s+=a[i+1]*b[i+1]; s+=a[i+2]*b[i+2]; s+=a[i+3]*b[i+3];}
    for(;i<n;++i)s+=a[i]*b[i]; out[0]=s;""", "Four-way multiply/load scheduling with ordered sum"),
        "stencil": ("""if(n<3)return;
    int i=1; float left=a[0],mid=a[1];
    for(;i+2<n;i+=2){
        const float r=a[i+1], next=a[i+2];
        out[i]=(left+mid+r)*.25f; out[i+1]=(mid+r+next)*.25f;
        left=r; mid=next;
    }
    if(i+1<n)out[i]=(left+mid+a[i+1])*.25f;""", "Two-output sliding stencil window"),
        "prefix_sum": ("""float s=0.f; int i=0;
    for(;i+3<n;i+=4){
        s+=a[i]; out[i]=s; s+=a[i+1]; out[i+1]=s;
        s+=a[i+2]; out[i+2]=s; s+=a[i+3]; out[i+3]=s;
    }
    for(;i<n;++i){s+=a[i]; out[i]=s;}""", "Register-carried scan with ordered partial sums"),
    }
    if operation not in bodies:
        return []
    body, strategy = bodies[operation]
    return [Proposal(source=source_code(body, language), strategy=strategy,
                     assumptions=["IR-derived expression and output footprint", "Original f32 ordering retained"]).model_dump()]

def assemble(packet):
    records = {}
    for key, case in packet.items():
        operation, evidence = OBSERVATIONS[key[:10]]
        contract = Contract.model_validate(case["contract"])
        memory = "undetermined" if operation == "unknown" else ("row-major, strided inner B loads" if contract.layout == "matrix" else "indexed contiguous arrays")
        dependencies = {
            "matrix_multiplication": ["ordered k reduction per output cell"],
            "dot_product": ["ordered product accumulator"], "reduction": ["ordered sum accumulator"],
            "prefix_sum": ["loop-carried sum exposed at each output"], "stencil": ["fixed neighbor offsets"],
        }
        semantic = build_ir(operation, contract, [evidence], dependencies.get(operation, []), memory)
        semantic.hypotheses[0].confidence = 0.85 if operation != "unknown" else 0.65
        records[key] = {"semantic_ir": semantic.model_dump(), "proposals": proposals(operation, contract.language),
                        "provenance": {"method": "Codex agent-assisted offline LLVM IR review and source synthesis",
                                       "date": "2026-12-10", "input": "Normalized Clang 19.1.7 IR / ABI / contract",
                                       "limitations": "Same agent authored dataset and reviewed blinded packets; no live provider inference or independent generalization trial."}}
    return records

if __name__ == "__main__":
    import json
    from pathlib import Path
    import sys
    data = json.loads(Path(sys.argv[1]).read_text())
    Path("experiments/recorded.json").write_text(json.dumps(assemble(data), indent=2) + "\n")
