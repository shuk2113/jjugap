package io.github.shuk2113.jjugap;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.RadialGradient;
import android.graphics.RectF;
import android.graphics.Shader;
import android.graphics.Typeface;
import android.os.SystemClock;
import android.view.View;

/** 홈 화면 위에 떠 있는 쭈·갑 계수기 두 개 (앱 안 계수기와 같은 '검정 무광' 모양 · 가로로 나란히) */
public class BubbleView extends View {
    final float dp;
    final Paint body = new Paint(Paint.ANTI_ALIAS_FLAG), rim = new Paint(Paint.ANTI_ALIAS_FLAG), win = new Paint(Paint.ANTI_ALIAS_FLAG),
        cell = new Paint(Paint.ANTI_ALIAS_FLAG), digit = new Paint(Paint.ANTI_ALIAS_FLAG), label = new Paint(Paint.ANTI_ALIAS_FLAG),
        btn = new Paint(Paint.ANTI_ALIAS_FLAG), btnRim = new Paint(Paint.ANTI_ALIAS_FLAG), sign = new Paint(Paint.ANTI_ALIAS_FLAG);
    static final String[] AB = { "쭈", "갑" };
    static final int[] COL = { 0xFFE8604A, 0xFFB8803A };
    final int[] n = { 0, 0 }, old = { 0, 0 };
    final long[] at = { 0, 0 };
    int press = -1;   // 누르고 있는 단추: 0 쭈− 1 쭈+ 2 갑− 3 갑+
    static final float D = 66, GAP = 8, PAD = 4;   // 계수기 지름 · 사이 · 둘레 여백 (그림 단위)
    static final float K = 1.5f;   // 실제 크기 = 그림 단위 × 1.5 dp (사용자 2026-12-11: 누르기 편하게 1.5배)

    public BubbleView(Context c) {
        super(c);
        dp = getResources().getDisplayMetrics().density * K;
        setLayerType(LAYER_TYPE_SOFTWARE, null);   // 그림자
        rim.setStyle(Paint.Style.STROKE);
        rim.setStrokeWidth(3 * dp);
        win.setColor(0xFF0A0B0C);
        digit.setColor(0xFF111111);
        digit.setTextAlign(Paint.Align.CENTER);
        digit.setTextSize(14 * dp);
        digit.setTypeface(Typeface.create(Typeface.MONOSPACE, Typeface.BOLD));
        label.setTextAlign(Paint.Align.CENTER);
        label.setTextSize(10 * dp);
        label.setTypeface(Typeface.create(Typeface.DEFAULT, Typeface.BOLD));
        btnRim.setStyle(Paint.Style.STROKE);
        btnRim.setStrokeWidth(1.5f * dp);
        sign.setColor(Color.WHITE);
        sign.setStrokeWidth(2 * dp);
        sign.setStrokeCap(Paint.Cap.ROUND);
    }

    static int widthDp() { return Math.round((2 * D + GAP + 2 * PAD) * K); }
    static int heightDp() { return Math.round((D + 2 * PAD) * K); }

    void setCounts(int jj, int gap) {
        int[] v = { jj, gap };
        for (int i = 0; i < 2; i++) if (v[i] != n[i]) { old[i] = n[i]; n[i] = v[i]; at[i] = SystemClock.uptimeMillis(); }
        invalidate();
    }

    float cx(int i) { return (PAD + D / 2 + i * (D + GAP)) * dp; }
    float cy() { return (PAD + D / 2) * dp; }

    /** 누른 자리: 0 쭈− 1 쭈+ 2 갑− 3 갑+ · 10 쭈 숫자 창 · 11 갑 숫자 창 · -1 몸통 (끌기) */
    int hit(float x, float y) {
        int best = -1; double bd = 17 * dp;   // − + 는 단추 둘레까지 넓게, 둘 중 가까운 쪽
        for (int i = 0; i < 2; i++) {
            float X = cx(i), Y = cy();
            if (Math.abs(x - X) < 28 * dp && y > Y - 18 * dp && y < Y + 4 * dp) return 10 + i;
            for (int k = 0; k < 2; k++) {
                double d = Math.hypot(x - (X + (k == 0 ? -12 : 12) * dp), y - (Y + 16 * dp));
                if (d < bd) { bd = d; best = i * 2 + k; }
            }
        }
        return best;
    }

    void setPress(int p) { if (p != press) { press = p; invalidate(); } }

    @Override
    protected void onDraw(Canvas c) {
        boolean anim = false;
        for (int i = 0; i < 2; i++) {
            float X = cx(i), Y = cy(), R = D / 2 * dp - 1.5f * dp;
            body.setShader(new RadialGradient(X, Y - R * 0.36f, R * 1.4f, 0xFF3A3E42, 0xFF16181A, Shader.TileMode.CLAMP));
            body.setShadowLayer(5 * dp, 0, 2 * dp, 0x66000000);
            c.drawCircle(X, Y, R, body);
            rim.setColor(COL[i]);
            c.drawCircle(X, Y, R, rim);
            label.setColor(COL[i]);
            c.drawText(AB[i], X, Y - 20 * dp, label);
            // 숫자 창 (흰 칸 세 개, 바뀐 자리는 굴러 내려온다)
            float cw = 13 * dp, ch = 18 * dp, g = 1 * dp, ww = 3 * cw + 2 * g + 4 * dp, top = Y - 17 * dp;
            c.drawRoundRect(new RectF(X - ww / 2, top, X + ww / 2, top + ch + 4 * dp), 3 * dp, 3 * dp, win);
            String s = String.format("%03d", Math.max(0, Math.min(999, n[i]))), o = String.format("%03d", Math.max(0, Math.min(999, old[i])));
            float f = Math.min(1f, (SystemClock.uptimeMillis() - at[i]) / 220f); if (f < 1) anim = true;
            for (int k = 0; k < 3; k++) {
                float l = X - ww / 2 + 2 * dp + k * (cw + g), t = top + 2 * dp;
                RectF r = new RectF(l, t, l + cw, t + ch);
                cell.setShader(new LinearGradient(0, t, 0, t + ch, new int[] { 0xFFFFFFFF, 0xFFE4E4E0, 0xFFFFFFFF }, null, Shader.TileMode.CLAMP));
                c.drawRoundRect(r, 2 * dp, 2 * dp, cell);
                c.save(); c.clipRect(r);
                float base = t + ch / 2 - (digit.ascent() + digit.descent()) / 2;
                if (s.charAt(k) != o.charAt(k) && f < 1) {
                    float e = 1 - (1 - f) * (1 - f) * (1 - f);
                    c.drawText(String.valueOf(o.charAt(k)), l + cw / 2, base + e * ch, digit);
                    c.drawText(String.valueOf(s.charAt(k)), l + cw / 2, base - (1 - e) * ch, digit);
                } else c.drawText(String.valueOf(s.charAt(k)), l + cw / 2, base, digit);
                c.restore();
            }
            // − + 단추
            for (int k = 0; k < 2; k++) {
                float bx = X + (k == 0 ? -12 : 12) * dp, by = Y + 16 * dp, br = (k == 0 ? 9 : 10) * dp * (press == i * 2 + k ? 0.86f : 1f);
                if (k == 0) { btn.setColor(0xFF2A2D31); c.drawCircle(bx, by, br, btn); btnRim.setColor(COL[i]); c.drawCircle(bx, by, br, btnRim); }
                else { btn.setColor(COL[i]); c.drawCircle(bx, by, br, btn); }
                float a = 4f * dp;
                c.drawLine(bx - a, by, bx + a, by, sign);
                if (k == 1) c.drawLine(bx, by - a, bx, by + a, sign);
            }
        }
        if (anim) postInvalidateOnAnimation();
    }
}
