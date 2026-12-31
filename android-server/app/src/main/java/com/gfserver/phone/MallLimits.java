package com.gfserver.phone;

import android.app.AlertDialog;
import android.content.Context;
import android.database.DataSetObserver;
import android.graphics.Color;
import android.text.InputType;
import android.view.View;
import android.view.ViewGroup;
import android.widget.BaseAdapter;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.TextView;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.WeakHashMap;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Native mall list. The value lives with the activity and product id, never the recycled row. */
public final class MallLimits {
    private static final WeakHashMap<Context, MallLimits> sessions = new WeakHashMap<>();
    private final Map<String, JSONObject> goods = new HashMap<>();
    private final Map<String, Object> changes = new HashMap<>();

    // Page lifetime is independent of the edit session replaced by load().
    public static void addDeselect(LinearLayout page, ListView list, Button save, List<?> mallFiltered) {
        Button button = new Button(page.getContext());
        page.addView(button, page.indexOfChild(list));
        BaseAdapter adapter = (BaseAdapter) list.getAdapter();
        DataSetObserver observer = new DataSetObserver() {
            @Override public void onChanged() {
                int count = mallFiltered.size();
                button.setText("全不选（当前筛选 " + count + " 件）");
                button.setEnabled(save.isEnabled() && count > 0);
            }
        };
        // The native filter updates the same list and notifies this adapter on every search/page change.
        adapter.registerDataSetObserver(observer);
        save.setTag(observer);
        observer.onChanged();
        button.setOnClickListener(v -> {
            if (!button.isEnabled() || !save.isEnabled() || mallFiltered.isEmpty()) return;
            deselect(page.getContext(), mallFiltered, adapter);
        });
    }

    public static void updateDeselect(Button save) {
        // Called directly after updateMallButtons sets the native loading/saving gate.
        ((DataSetObserver) save.getTag()).onChanged();
    }

    private static void deselect(Context activity, List<?> mallFiltered, BaseAdapter adapter) {
        // The host types are only available in classes3.dex. NoBadge checks both members before merging.
        try {
            Method footer = activity.getClass().getDeclaredMethod("updateMallFooter");
            Field selected = mallFiltered.get(0).getClass().getDeclaredField("selected");
            footer.setAccessible(true);
            selected.setAccessible(true);
            for (Object item : mallFiltered) selected.setBoolean(item, false);
            adapter.notifyDataSetChanged();
            footer.invoke(activity);
        } catch (ReflectiveOperationException e) {
            throw new IllegalStateException("商城后台接口不匹配", e);
        }
    }

    public static void load(Context context, JSONObject result) {
        JSONArray items = result.optJSONArray("items");
        if (items == null) return;
        MallLimits session = new MallLimits();
        for (int i = 0; i < items.length(); ++i) {
            JSONObject entry = items.optJSONObject(i);
            if (entry != null && entry.has("default_limit")) session.goods.put(entry.optString("id"), entry);
        }
        sessions.put(context, session);
    }

    public static void apply(Context context, JSONObject body) throws JSONException {
        MallLimits session = sessions.get(context);
        JSONArray keep = body.optJSONArray("keep");
        if (session == null || keep == null || session.changes.isEmpty()) return;
        JSONObject values = new JSONObject();
        for (int i = 0; i < keep.length(); ++i) {
            String id = keep.optString(i);
            if (session.changes.containsKey(id)) values.put(id, session.changes.get(id));
        }
        body.put("limits", values);
    }

    private Object value(String id, JSONObject item) {
        return changes.containsKey(id) ? changes.get(id) : item.opt("limit");
    }

    public static void bind(TextView cell, String id, TextView status) {
        // The checkbox already shows the selection. Release the entire badge column on reuse.
        status.setVisibility(View.GONE);
        render(cell, id);
    }

    private static void render(TextView cell, String id) {
        MallLimits session = sessions.get(cell.getContext());
        cell.setOnClickListener(null);
        cell.setClickable(false);
        JSONObject item = session == null ? null : session.goods.get(id);
        if (item == null) return;
        int width = Math.round(76 * cell.getResources().getDisplayMetrics().density);
        ViewGroup.LayoutParams layout = cell.getLayoutParams();
        if (layout.width != width) {
            layout.width = width;
            cell.setLayoutParams(layout);
        }
        cell.setSingleLine(false);
        cell.setMaxLines(2);
        cell.setTextSize(12);
        cell.setMinHeight(Math.round(44 * cell.getResources().getDisplayMetrics().density));
        String fixed = item.optString("fixed");
        boolean editable = fixed.isEmpty();
        Object value = session.value(id, item);
        String label = !editable ? (fixed.startsWith("有效期") ? "按期 1 次" : "仅 1 次")
                : value instanceof Number ? "总限 " + value : item.optString("default_limit");
        cell.setText(id + "\n" + (editable ? "改 · " : "") + label);
        cell.setContentDescription(item.optString("name") + "，" + (editable ? "修改限购，" : fixed) + label);
        cell.setTextColor(Color.parseColor(editable ? "#168FA9" : "#888F99"));
        if (editable) cell.setOnClickListener(v -> session.edit(cell, id, item));
    }

    private void edit(TextView cell, String id, JSONObject item) {
        Context context = cell.getContext();
        EditText input = new EditText(context);
        input.setInputType(InputType.TYPE_CLASS_NUMBER);
        input.setHint("填 1 至 999，留空恢复默认");
        Object v = value(id, item);
        if (v instanceof Number) input.setText(v.toString());
        input.setSelectAllOnFocus(true);
        AlertDialog dialog = new AlertDialog.Builder(context)
                .setTitle(item.optString("name"))
                .setMessage("每个账号总限购次数　·　默认" + item.optString("default_limit")
                        + "\n已购次数保留。确认后，请点商城页的保存按钮。")
                .setView(input).setNegativeButton("取消", null)
                .setPositiveButton("确定", null).create();
        dialog.setOnShowListener(shown -> dialog.getButton(AlertDialog.BUTTON_POSITIVE)
                .setOnClickListener(button -> {
                    String text = input.getText().toString().trim();
                    if (!text.isEmpty() && !text.matches("[1-9][0-9]{0,2}")) {
                        input.setError("请输入 1 至 999 的整数，或留空恢复默认");
                        return;
                    }
                    if (sessions.get(context) != this || !cell.getText().toString().startsWith(id + "\n")) {
                        dialog.dismiss();
                        return;
                    }
                    changes.put(id, text.isEmpty() ? JSONObject.NULL : Integer.valueOf(text));
                    if (cell.getParent() instanceof ViewGroup) {
                        ViewGroup parent = (ViewGroup) cell.getParent();
                        for (int i = 0; i < parent.getChildCount(); ++i) {
                            View child = parent.getChildAt(i);
                            if (child instanceof CheckBox) ((CheckBox)child).setChecked(true);
                        }
                    }
                    render(cell, id);
                    dialog.dismiss();
                }));
        dialog.show();
    }
}
