#include <assert.h>
#include <stdio.h>
#include "../main/lka_pwm_mixer.h"
int main(void)
{
    int l,r;
    assist_mix_forward(25,6,&l,&r);
    assert(l==-31 && r==-19);
    assist_mix_forward(25,-6,&l,&r);
    assert(l==-19 && r==-31);
    assist_mix_forward(25,0,&l,&r);
    assert(l==-25 && r==-25);
    assist_mix_forward(3,15,&l,&r);
    assert(l==-6 && r==0);
    assist_mix_forward(98,15,&l,&r);
    assert(l==-100 && r==-96);
    for(int p=0;p<=100;++p) for(int t=-30;t<=30;++t) {
        assist_mix_forward(p,t,&l,&r);
        assert(l>=-100 && l<=0 && r>=-100 && r<=0);
        assert(l+r==-2*p);
        assert(l-r>=-30 && l-r<=30);
        if(t>0) assert(l<=r);
        if(t<0) assert(l>=r);
        if(!p || p==100 || !t) assert(l==r);
    }
    puts("LKA symmetric PWM mixer PASS");
    return 0;
}
