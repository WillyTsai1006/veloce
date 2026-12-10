"""Reviewed numerical sources. Labels remain outside the inference request."""
from core.schema import Contract

BODIES = {
    "elementwise": [
        "for(int i=0;i<n;++i) out[i]=a[i]*b[i]+b[i];",
        "for(int i=n;i>0;){--i; float p=a[i]*b[i]; out[i]=p+b[i];}",
        "for(int i=0;i<n;){ float v=b[i]; out[i]=a[i]*v+v; ++i; }",
    ],
    "reduction": [
        "float sum=0; for(int i=0;i<n;++i) sum+=a[i]; out[0]=sum;",
        "float t=0; const float* p=a; while(p!=a+n){t+=*p; ++p;} out[0]=t;",
        "float v=0; for(int i=0;i<n;i+=2){v+=a[i]; if(i+1<n)v+=a[i+1];} out[0]=v;",
    ],
    "dot_product": [
        "float sum=0; for(int i=0;i<n;++i) sum+=a[i]*b[i]; out[0]=sum;",
        "float t=0; const float* p=b; for(const float* q=a;q!=a+n;++q){t+=*q**p; ++p;} out[0]=t;",
        "float v=0; int i=0; for(;i+1<n;i+=2){v+=a[i]*b[i]; v+=a[i+1]*b[i+1];} if(i<n)v+=a[i]*b[i]; out[0]=v;",
    ],
    "matrix_multiplication": [
        "for(int i=0;i<n;++i) for(int j=0;j<n;++j){float v=0; for(int k=0;k<n;++k)v+=a[i*n+k]*b[k*n+j]; out[i*n+j]=v;}",
        "for(int j=0;j<n;++j) for(int i=0;i<n;++i){float v=0; for(int k=0;k<n;++k)v+=a[i*n+k]*b[k*n+j]; out[i*n+j]=v;}",
        "for(int p=0;p<n*n;++p){ int row=p/n*n,col=p%n; float v=0; for(int k=0;k<n;++k)v+=b[k*n+col]*a[row+k]; out[p]=v; }",
    ],
    "stencil": [
        "for(int i=1;i+1<n;++i) out[i]=(a[i-1]+a[i]+a[i+1])*0.25f;",
        "for(int i=n-2;i>0;--i) out[i]=(a[i-1]+a[i]+a[i+1])*0.25f;",
        "if(n<3)return; float l=a[0],c=a[1]; for(int i=1;i<n-1;++i){float r=a[i+1];out[i]=(l+c+r)*0.25f;l=c;c=r;}",
    ],
    "prefix_sum": [
        "float v=0; for(int i=0;i<n;++i){ v+=a[i]; out[i]=v; }",
        "float v=0; int i=0; while(i<n){ v+=a[i]; out[i++]=v; }",
        "if(!n)return; out[0]=0.f+a[0]; for(int i=1;i<n;++i) out[i]=out[i-1]+a[i];",
    ],
    "unknown": [
        "for(int i=0;i<n;++i){int j=(i*17+5)%n;out[i]=a[j]+b[i];}",
        "for(int i=0;i<n;++i){int j=(a[i]>0.f)?i:n-i-1;out[i]=b[j];}",
    ],
}
SIGNATURE = "void kernel(const float *a, const float *b, float *out, int n)"

def source_code(body, language="cpp"):
    link = 'extern "C" ' if language == "cpp" else ""
    return link + SIGNATURE + " {\n    " + body + "\n}\n"

def dataset():
    result = {}
    for operation, bodies in BODIES.items():
        for variant, body in enumerate(bodies, 1):
            name = f"{operation}-{variant}"
            language = "c" if variant == 2 else "cpp"
            contract = Contract(language=language, layout="matrix" if operation == "matrix_multiplication" else "vector")
            result[name] = {"label": operation, "source": source_code(body, language), "contract": contract.model_dump()}
    return result
