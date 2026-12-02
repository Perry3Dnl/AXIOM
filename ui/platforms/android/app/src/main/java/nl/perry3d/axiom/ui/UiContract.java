package nl.perry3d.axiom.ui;
import android.util.JsonReader;
import android.util.JsonToken;
import org.json.*;
import java.io.*;
import java.nio.*;
import java.nio.charset.*;
import java.util.*;

/** Strict, bounded counter-profile validation. No widget or application-state code. */
final class UiContract {
    static final long MAX=9007199254740991L;
    static final class Node {
        final String id, kind, text;
        final boolean enabled;
        final List<Node> children;
        Node(String id,String kind,String text,boolean enabled,List<Node> children) {
            this.id=id; this.kind=kind; this.text=text; this.enabled=enabled;
            this.children=Collections.unmodifiableList(children);
        }
    }
    static final class Snapshot {
        final long revision;
        final String title;
        final Node root;
        final Map<String,Node> targets;
        Snapshot(long revision,String title,Node root,Map<String,Node> targets) {
            this.revision=revision; this.title=title; this.root=root;
            this.targets=Collections.unmodifiableMap(targets);
        }
    }
    final String token;
    long revision, nextSeq=1;
    boolean closed, awaiting;
    private Snapshot current;
    UiContract(String token) {
        check(token.matches("[0-9a-f]{32}"),"invalid session"); this.token=token;
    }
    static void check(boolean ok,String message) { if(!ok) throw new IllegalArgumentException(message); }
    private static void fields(JSONObject o,String... names) throws JSONException {
        Set<String> actual=new HashSet<>(); Iterator<String> keys=o.keys();
        while(keys.hasNext()) actual.add(keys.next());
        check(actual.equals(new HashSet<>(Arrays.asList(names))),"unexpected fields");
    }
    private static String text(Object value,int limit) {
        check(value instanceof String,"text required"); String s=(String)value;
        check(s.codePointCount(0,s.length())<=limit,"text limit");
        for(int i=0;i<s.length();i++) {
            char c=s.charAt(i);
            if(Character.isHighSurrogate(c)) { check(i+1<s.length()&&Character.isLowSurrogate(s.charAt(i+1)),"surrogate"); i++; }
            else check(!Character.isLowSurrogate(c),"surrogate");
        }
        return s;
    }
    private static long integer(Object value) {
        check(value instanceof Long,"integer required"); long v=(Long)value;
        check(v>=1&&v<=MAX,"integer range"); return v;
    }
    private static Object read(JsonReader r,int depth) throws Exception {
        check(depth<=40,"JSON nesting limit");
        JsonToken t=r.peek();
        if(t==JsonToken.BEGIN_OBJECT) {
            r.beginObject(); JSONObject o=new JSONObject();
            while(r.hasNext()) {
                String key=r.nextName(); check(!o.has(key),"duplicate key");
                o.put(key,read(r,depth+1));
            }
            r.endObject(); return o;
        }
        if(t==JsonToken.BEGIN_ARRAY) {
            r.beginArray(); JSONArray a=new JSONArray();
            while(r.hasNext()) { check(a.length()<256,"array limit"); a.put(read(r,depth+1)); }
            r.endArray(); return a;
        }
        if(t==JsonToken.STRING) return text(r.nextString(),65536);
        if(t==JsonToken.BOOLEAN) return r.nextBoolean();
        if(t==JsonToken.NUMBER) {
            String n=r.nextString(); check(n.matches("0|[1-9][0-9]*"),"integer required");
            return Long.valueOf(n);
        }
        throw new IllegalArgumentException("unsupported JSON value");
    }
    Snapshot prepare(byte[] bytes) throws Exception {
        check(!closed,"session closed");
        check(bytes!=null&&bytes.length<=65536,"frame limit");
        CharsetDecoder decoder=StandardCharsets.UTF_8.newDecoder()
            .onMalformedInput(CodingErrorAction.REPORT).onUnmappableCharacter(CodingErrorAction.REPORT);
        String json=decoder.decode(ByteBuffer.wrap(bytes)).toString();
        Object value;
        try(JsonReader r=new JsonReader(new StringReader(json))) {
            r.setLenient(false); value=read(r,0); check(r.peek()==JsonToken.END_DOCUMENT,"trailing JSON");
        }
        check(value instanceof JSONObject,"snapshot required"); JSONObject o=(JSONObject)value;
        fields(o,"version","session","revision","title","root");
        check(integer(o.get("version"))==1,"unsupported version");
        check(token.equals(text(o.get("session"),32)),"wrong session");
        long rev=integer(o.get("revision")); check(rev==revision+1,"unexpected revision");
        String title=text(o.get("title"),200);
        Map<String,Node> nodes=new HashMap<>();
        Node root=node(o.get("root"),1,nodes);
        return new Snapshot(rev,title,root,nodes);
    }
    private static Node node(Object value,int depth,Map<String,Node> nodes) throws Exception {
        check(depth<=16&&value instanceof JSONObject,"invalid node");
        JSONObject o=(JSONObject)value;
        String id=text(o.get("id"),64),kind=text(o.get("kind"),20);
        check(id.matches("[A-Za-z][A-Za-z0-9_-]{0,63}")&&!nodes.containsKey(id),"invalid/duplicate id");
        check(nodes.size()<256,"node limit");
        nodes.put(id,null);
        List<Node> children=new ArrayList<>(); String label=""; boolean enabled=false;
        if(kind.equals("text")) { fields(o,"id","kind","text"); label=text(o.get("text"),16384); }
        else if(kind.equals("button")) {
            fields(o,"id","kind","text","enabled"); label=text(o.get("text"),200);
            check(o.get("enabled") instanceof Boolean,"enabled must be Boolean"); enabled=o.getBoolean("enabled");
        } else if(kind.equals("row")||kind.equals("column")||kind.equals("scroll")) {
            fields(o,"id","kind","children"); JSONArray a=o.getJSONArray("children");
            check(a.length()<=64&&(!kind.equals("scroll")||a.length()==1),"children limit");
            for(int i=0;i<a.length();i++) children.add(node(a.get(i),depth+1,nodes));
        } else throw new IllegalArgumentException("unsupported counter-profile widget");
        Node n=new Node(id,kind,label,enabled,children); nodes.put(id,n); return n;
    }
    void commit(Snapshot s) {
        check(!closed&&s.revision==revision+1,"unexpected commit");
        current=s; revision=s.revision; awaiting=false;
    }
    String activate(String id,long capturedRevision) {
        if(closed||awaiting||current==null||capturedRevision!=revision) return null;
        Node n=current.targets.get(id);
        if(n==null||!n.kind.equals("button")||!n.enabled||nextSeq>MAX) return null;
        nextSeq++; awaiting=true; return id;
    }
    void close() { closed=true; current=null; }
}
