package com.taticanalytics.frontend.text;

import static org.junit.jupiter.api.Assertions.assertAll;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.text.MessageFormat;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Objects;
import java.util.PropertyResourceBundle;
import java.util.Set;
import java.util.TreeSet;
import java.util.regex.Pattern;
import java.util.stream.IntStream;

import javax.xml.XMLConstants;
import javax.xml.parsers.DocumentBuilderFactory;
import javax.tools.ToolProvider;

import com.sun.source.tree.CompilationUnitTree;
import com.sun.source.tree.ExpressionTree;
import com.sun.source.tree.LiteralTree;
import com.sun.source.tree.MethodInvocationTree;
import com.sun.source.tree.NewClassTree;
import com.sun.source.tree.ParameterizedTypeTree;
import com.sun.source.tree.Tree;
import com.sun.source.util.JavacTask;
import com.sun.source.util.TreeScanner;
import com.sun.source.util.Trees;

import org.junit.jupiter.api.Test;
import org.w3c.dom.Element;

class UiTextCatalogTest {
    private static final Set<String> TEXT_PROPERTIES =
            Set.of("text", "promptText", "accessibleText", "accessibleHelp", "title");
    private static final Set<String> TEXT_METHODS =
            Set.of("setText", "setPromptText", "setAccessibleText", "setAccessibleHelp", "setTitle",
                    "setHeaderText", "setContentText", "showLoading", "showEmpty", "showError");
    private static final Set<String> TEXT_CONSTRUCTORS =
            Set.of("Label", "Button", "Tooltip", "TableColumn", "CheckBox", "RadioButton", "Menu",
                    "MenuItem", "Text", "TextField", "Hyperlink", "TitledPane", "ExtensionFilter");
    private static final Pattern PLACEHOLDER = Pattern.compile("\\{\\s*\\d+\\s*[,}]");
    private static final String FXML_NAMESPACE = "http://javafx.com/fxml/1";

    @Test
    void everyUiTextKeyIsDeclaredAndUsedByTheApplication() throws Exception {
        Set<String> used = new TreeSet<>();
        checkJava(used);
        checkFxml(used);

        for (UiLanguage language : UiLanguage.values()) {
            Set<String> unused = new TreeSet<>(UiText.resources(language).keySet());
            unused.removeAll(used);
            assertTrue(unused.isEmpty(), () -> "Unused catalog keys in " + language.code() + ": " + unused);
        }
    }

    @Test
    void everyLanguageCatalogHasTheSameKeys() {
        Set<String> ptKeys = new TreeSet<>(UiText.resources(UiLanguage.PT_BR).keySet());
        for (UiLanguage language : UiLanguage.values()) {
            var resources = UiText.resources(language);
            Set<String> keys = new TreeSet<>(resources.keySet());
            assertEquals(ptKeys, keys, () -> "Catalog keys differ between pt-BR and " + language.code());
            for (String key : keys) {
                assertFalse(resources.getString(key).isBlank(),
                        () -> "Blank catalog value for " + key + " in " + language.code());
            }
        }
    }

    @Test
    void wordingMatchesThePortugueseSnapshot() throws IOException {
        try (var stream = Objects.requireNonNull(getClass().getResourceAsStream("ui_pt_BR.snapshot.properties"));
                var reader = new InputStreamReader(stream, StandardCharsets.UTF_8)) {
            var snapshot = new PropertyResourceBundle(reader);
            var catalog = UiText.resources(UiLanguage.PT_BR);
            assertEquals(new TreeSet<>(snapshot.keySet()), new TreeSet<>(catalog.keySet()), "Snapshot keys");
            assertAll(snapshot.keySet().stream().sorted()
                    .map(key -> () -> assertEquals(snapshot.getString(key), catalog.getString(key), key)));
        }
    }

    private static void checkJava(Set<String> used) throws IOException {
        var compiler = ToolProvider.getSystemJavaCompiler();
        try (var files = compiler.getStandardFileManager(null, null, StandardCharsets.UTF_8)) {
            var sources = files.getJavaFileObjectsFromPaths(sourceFiles("src/main/java", ".java"));
            var task = (JavacTask) compiler.getTask(null, files, null, List.of("-proc:none"), null, sources);
            var positions = Trees.instance(task).getSourcePositions();
            Set<String> catalogValues = new HashSet<>();
            UiText.resources().keySet().forEach(key -> catalogValues.add(UiText.text(key)));

            for (CompilationUnitTree unit : task.parse()) {
                boolean catalogImplementation = Path.of(unit.getSourceFile().getName())
                        .getFileName().toString().equals("UiText.java");
                new TreeScanner<Void, Void>() {
                    @Override
                    public Void visitMethodInvocation(MethodInvocationTree call, Void unused) {
                        String name = simpleName(call.getMethodSelect());
                        if (name.equals("text") && !catalogImplementation) {
                            var arguments = call.getArguments();
                            assertFalse(arguments.isEmpty(), () -> location(call) + " has no catalog key");
                            var key = assertInstanceOf(LiteralTree.class, arguments.get(0),
                                    () -> location(call) + " must use a literal catalog key");
                            String value = assertInstanceOf(String.class, key.getValue(), location(call));
                            checkKey(value, arguments.size() - 1, location(call), used);
                            arguments.stream().skip(1).forEach(argument -> scan(argument, null));
                            return null;
                        }
                        if (TEXT_METHODS.contains(name)) {
                            checkTextArgument(call.getArguments());
                        }
                        return super.visitMethodInvocation(call, unused);
                    }

                    @Override
                    public Void visitNewClass(NewClassTree call, Void unused) {
                        if (TEXT_CONSTRUCTORS.contains(simpleName(call.getIdentifier()))) {
                            checkTextArgument(call.getArguments());
                        }
                        return super.visitNewClass(call, unused);
                    }

                    @Override
                    public Void visitLiteral(LiteralTree literal, Void unused) {
                        if (literal.getValue() instanceof String value) {
                            assertFalse(catalogValues.contains(value),
                                    () -> location(literal) + " duplicates catalog text: " + value);
                        }
                        return null;
                    }

                    private void checkTextArgument(List<? extends ExpressionTree> arguments) {
                        if (arguments.isEmpty()) {
                            return;
                        }
                        // Follow inline expressions such as ternaries and concatenation. The outer
                        // scanner checks method calls separately and still visits their arguments.
                        new TreeScanner<Void, Void>() {
                            @Override
                            public Void visitMethodInvocation(MethodInvocationTree call, Void unused) {
                                return null;
                            }

                            @Override
                            public Void visitLiteral(LiteralTree literal, Void unused) {
                                if (literal.getValue() instanceof String value) {
                                    assertTrue(value.isBlank(),
                                            () -> location(literal) + " has a literal UI text: " + value);
                                }
                                return null;
                            }
                        }.scan(arguments.get(0), null);
                    }

                    private String location(Tree tree) {
                        long position = positions.getStartPosition(unit, tree);
                        return unit.getSourceFile().getName() + ":" + unit.getLineMap().getLineNumber(position);
                    }
                }.scan(unit, null);
            }
        }
    }

    private static String simpleName(Tree expression) {
        if (expression instanceof ParameterizedTypeTree parameterized) {
            expression = parameterized.getType();
        }
        String name = expression.toString();
        return name.substring(name.lastIndexOf('.') + 1);
    }

    private static void checkFxml(Set<String> used) throws Exception {
        var factory = DocumentBuilderFactory.newInstance();
        factory.setNamespaceAware(true);
        factory.setAttribute(XMLConstants.ACCESS_EXTERNAL_DTD, "");
        factory.setAttribute(XMLConstants.ACCESS_EXTERNAL_SCHEMA, "");
        var builder = factory.newDocumentBuilder();
        for (Path file : sourceFiles("src/main/resources/fxml", ".fxml")) {
            var elements = builder.parse(file.toFile()).getElementsByTagName("*");
            for (int i = 0; i < elements.getLength(); i++) {
                Element element = (Element) elements.item(i);
                for (String property : TEXT_PROPERTIES) {
                    checkFxmlText(element.getAttribute(property), file + " @" + property, used);
                }
                if (TEXT_PROPERTIES.contains(element.getLocalName())) {
                    String location = file + " <" + element.getTagName() + ">";
                    checkFxmlText(element.getTextContent().strip(), location, used);
                    for (var child = element.getFirstChild(); child != null; child = child.getNextSibling()) {
                        if (child instanceof Element value) {
                            checkFxmlText(value.getAttributeNS(FXML_NAMESPACE, "value"), location, used);
                        }
                    }
                }
            }
        }
    }

    private static void checkFxmlText(String value, String location, Set<String> used) {
        if (!value.isBlank()) {
            assertTrue(value.startsWith("%"), () -> location + " has a literal UI text: " + value);
            checkKey(value.substring(1), 0, location, used);
        }
    }

    private static void checkKey(String key, int argumentCount, String location, Set<String> used) {
        used.add(key);
        for (UiLanguage language : UiLanguage.values()) {
            String context = location + " [" + key + " @ " + language.code() + "]";
            var resources = UiText.resources(language);
            assertTrue(resources.containsKey(key), () -> context + " references a missing key");
            String pattern = resources.getString(key);
            assertFalse(pattern.isBlank(), () -> context + " has a blank value");
            if (argumentCount == 0) {
                assertFalse(PLACEHOLDER.matcher(pattern).find(), () -> context + " requires format arguments");
                continue;
            }

            // MessageFormat silently accepts a lone apostrophe, missing arguments and extra arguments.
            assertFalse(pattern.replace("''", "").contains("'"), () -> context + " has an unescaped apostrophe");
            var format = new MessageFormat(pattern, language.locale());
            assertEquals(argumentCount, format.getFormatsByArgumentIndex().length,
                    context + " has the wrong argument count");

            var arguments = new Object[argumentCount];
            Arrays.fill(arguments, 1);
            var rendered = format.formatToCharacterIterator(arguments);
            Set<Integer> indices = new TreeSet<>();
            for (int i = rendered.getBeginIndex(); i < rendered.getEndIndex(); ) {
                rendered.setIndex(i);
                if (rendered.getAttribute(MessageFormat.Field.ARGUMENT) instanceof Integer index) {
                    indices.add(index);
                }
                i = rendered.getRunLimit(MessageFormat.Field.ARGUMENT);
            }
            assertEquals(IntStream.range(0, argumentCount).boxed().toList(), List.copyOf(indices),
                    context + " must render every argument");
        }
    }

    private static List<Path> sourceFiles(String directory, String extension) throws IOException {
        try (var files = Files.walk(Path.of(directory))) {
            return files.filter(path -> path.toString().endsWith(extension)).sorted().toList();
        }
    }
}
