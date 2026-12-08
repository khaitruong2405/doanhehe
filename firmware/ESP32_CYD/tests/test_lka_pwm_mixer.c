#include <assert.h>
#include <stdio.h>
#include "../main/lka_pwm_mixer.h"
int main(void)
{
    int l,r;
    assist_mix_forward(25,6,&l,&r);
    assert(l==-19 && r==-31);
    assist_mix_forward(25,-6,&l,&r);
    assert(l==-31 && r==-19);
    assist_mix_forward(25,0,&l,&r);
    assert(l==-25 && r==-25);
    assist_mix_forward(3,15,&l,&r);
    assert(l==0 && r==-6);
    assist_mix_forward(98,15,&l,&r);
    assert(l==-96 && r==-100);
    for(int p=0;p<=100;++p) for(int t=-30;t<=30;++t) {
        assist_mix_forward(p,t,&l,&r);
        assert(l>=-100 && l<=0 && r>=-100 && r<=0);
        assert(l+r==-2*p);
        assert(l-r>=-30 && l-r<=30);
        /* Preserve the signed differential of the pre-symmetric mixer. */
        int old_l=-p, old_r=-p;
        int old_t=t>p?p:t< -p?-p:t;
        if(old_t>0) old_l+=old_t;
        else if(old_t<0) old_r-=old_t;
        if(l!=r) assert((l>r)==(old_l>old_r));
        int limit=p<100-p?p:100-p;
        if(limit>15) limit=15;
        int d=t>limit?limit:t< -limit?-limit:t;
        assert(l-r==2*d);
        if(!p || p==100 || !t) assert(l==r);
    }
    puts("LKA symmetric PWM mixer PASS");
    return 0;
}
