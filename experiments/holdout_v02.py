"""v0.2 synthetic holdout, with mathematical oracles separate from anonymous inputs."""
from core.schema import Contract
from examples.dataset import source_code

# The concise oracle expression uses a,b as current elements, and l,c,r as left,
# center and right stencil reads. s denotes the previous ordered accumulator.
CASES = [
    ("elementwise", "a-b", "for(int i=0;i<n;++i)out[i]=a[i]-b[i];", "vector"),
    ("elementwise", "(a+b)*0.5", "for(int i=0;i<n;++i)out[i]=(a[i]+b[i])*0.5f;", "vector"),
    ("elementwise", "a*b-a", "for(int i=0;i<n;++i)out[i]=a[i]*b[i]-a[i];", "vector"),
    ("elementwise", "a/(b+2.0)", "for(int i=0;i<n;++i)out[i]=a[i]/(b[i]+2.f);", "vector"),
    ("stencil", "l*0.5+c*0.25+r*0.125", "for(int i=1;i<n-1;++i)out[i]=a[i-1]*.5f+a[i]*.25f+a[i+1]*.125f;", "vector"),
    ("stencil", "(r-l)*0.5", "for(int i=1;i<n-1;++i)out[i]=(a[i+1]-a[i-1])*.5f;", "vector"),
    ("stencil", "l-r", "for(int i=n-2;i>0;--i)out[i]=a[i-1]-a[i+1];", "vector"),
    ("reduction", "s+a*a", "float s=0;for(int i=0;i<n;++i)s+=a[i]*a[i];out[0]=s;", "vector"),
    ("reduction", "s+(a-b)", "float s=0;for(int i=0;i<n;++i)s+=a[i]-b[i];out[0]=s;", "vector"),
    ("reduction", "s+a", "float s=0;for(int i=n;i>0;)s+=a[--i];out[0]=s;", "vector"),
    ("dot_product", "s+a*b", "float s=0;for(int i=0;i<n;++i){float z=b[i]*a[i];s+=z;}out[0]=s;", "vector"),
    ("prefix_sum", "s+(a*0.5)", "float s=0;for(int i=0;i<n;++i){s+=a[i]*.5f;out[i]=s;}", "vector"),
    ("prefix_sum", "s", "float s=0;for(int i=0;i<n;++i){out[i]=s;s+=a[i];}", "vector"),
    ("matrix_multiplication", None, "for(int i=0;i<n;++i)for(int j=0;j<n;++j){float s=0;for(int k=0;k<n;++k)s+=a[i*n+k]*b[j*n+k];out[i*n+j]=s;}", "matrix"),
    ("matrix_multiplication", None, "for(int i=0;i<n;++i)for(int j=0;j<n;++j){float s=0;for(int k=n;k>0;){--k;s+=a[i*n+k]*b[k*n+j];}out[i*n+j]=s;}", "matrix"),
    ("unknown", None, "for(int i=0;i<n;++i)out[i]=a[(i*5+1)%n]*b[i];", "vector"),
    ("unknown", None, "for(int i=0;i<n;++i)out[i]=a[i]>0.f?b[i]:a[n-1-i];", "vector"),
    ("unknown", None, "for(int i=0;i<n;++i)out[0]=a[i];", "vector"),
]

def cases():
    for i, (operation, expression, body, layout) in enumerate(CASES):
        lang = "c" if i%3 == 1 else "cpp"
        yield source_code(body, lang), Contract(language=lang, layout=layout), operation, expression
