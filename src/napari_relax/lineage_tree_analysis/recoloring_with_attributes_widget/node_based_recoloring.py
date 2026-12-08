"""Node based Recoloring tab."""

import os
from numbers import Number
from warnings import warn

import numpy as np
from napari.utils.notifications import show_warning
from psygnal import Signal
from qtpy.QtCore import Qt
from qtpy.QtGui import QDoubleValidator
from qtpy.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QSpacerItem,
    QVBoxLayout,
    QWidget,
)

from ..._util_classes import (
    Containerize,
    LayerCorrectorTreeProducer,
    TooltipButton,
)
from ..._util_classes.custom_colorboxes import ColorBoxLabel
from ..._utils import _select_active_lt_layer


def filter_dicts_of_objects_by_values(
    obj: object, type_of_object: type
) -> list[str]:
    """Find the dict attributes of an object whose values have a type.

    Parameters
    ----------
    obj : object
        The object to inspect, typically a LineageTree.
    type_of_object : type
        The type the values must have.

    Returns
    -------
    list[str]
        Names of the matching attributes.
    """
    attributes = []
    for attr in obj.__dict__:
        if (
            isinstance(obj.__getattribute__(attr), dict)
            and attr
            not in (
                "successor",
                "predecessor",
                "_successor",
                "_predecessor",
                "_time",
                "_comparisons",
            )
            and all(
                isinstance(i, type_of_object)
                for i in obj.__getattribute__(attr).values()
            )
            and obj.__getattribute__(attr)
        ):
            attributes.append(attr)
    return attributes


class LineeditCheckbox(QCheckBox):
    """Checkbox with a text field for a custom numeric value."""

    def __init__(self, parent=None):
        super().__init__("Custom value", parent)
        self.lineedit = QLineEdit()
        self.lineedit.setValidator(QDoubleValidator())
        self.lineedit.setPlaceholderText("Enter number here")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addSpacerItem(
            QSpacerItem(140, 20, QSizePolicy.Fixed, QSizePolicy.Minimum)
        )
        layout.addWidget(self.lineedit)

    def text(self):
        """Return the value typed in the text field.

        Returns
        -------
        int
            The value, truncated to an integer.
        """
        return int(self.lineedit.text())

    def setText(self, value: float):
        """Set the value of the text field.

        Parameters
        ----------
        value : float
            The value to show.
        """
        self.lineedit.setText(str(value))


class MissingData(QWidget):
    """Choice of how to color nodes without a value for the attribute.

    "Default Value" reveals the Custom value, Mean, Median and Min
    options.

    Parameters
    ----------
    parent : QWidget, optional
        The parent widget.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.check_black = QCheckBox("Black", self)
        self.check_black.setChecked(True)
        self.check_propagate = QCheckBox("Propagate from Ancestor", self)
        self.sibling = QCheckBox("Propagate from Sibling", self)
        self.check_default_value = QCheckBox("Default Value", self)
        self.buttongroup = QButtonGroup()
        self.buttongroup.addButton(self.check_black)
        self.buttongroup.addButton(self.sibling)
        self.buttongroup.addButton(self.check_propagate)
        self.buttongroup.addButton(self.check_default_value)
        self.buttongroup.setExclusive(True)
        self.buttongroup.buttonClicked.connect(self._select_checkbox)

        self.buttongroup_default = QButtonGroup()
        self.buttongroup_default.setExclusive(True)
        self.custom = LineeditCheckbox(self)
        self.mean = QCheckBox("Mean", self)
        self.median = QCheckBox("Median", self)
        self.min = QCheckBox("Min", self)
        self.buttongroup_default.addButton(self.mean)
        self.buttongroup_default.addButton(self.median)
        self.buttongroup_default.addButton(self.min)
        self.buttongroup_default.addButton(self.custom)

        subselection_layout = QVBoxLayout()
        subselection_layout.addWidget(self.custom)
        subselection_layout.addWidget(self.mean)
        subselection_layout.addWidget(self.median)
        subselection_layout.addWidget(self.min)

        for but in self.buttongroup_default.buttons():
            but.hide()

        default_selection_layout = QHBoxLayout()
        default_selection_layout.addSpacerItem(
            QSpacerItem(40, 20, QSizePolicy.Fixed, QSizePolicy.Minimum)
        )
        default_selection_layout.addLayout(subselection_layout)

        layout = QVBoxLayout()
        layout.addWidget(self.check_black)
        layout.addWidget(self.check_propagate)
        layout.addWidget(self.sibling)
        layout.addWidget(self.check_default_value)
        layout.addLayout(default_selection_layout)

        self.setLayout(layout)

    def _select_checkbox(self, button):
        if button.isChecked():
            if button == self.check_default_value:
                for but in self.buttongroup_default.buttons():
                    but.show()
                self.custom.setChecked(True)

            else:
                for but in self.buttongroup_default.buttons():
                    but.hide()

    def selected(self) -> str | None:
        """Return the selected method.

        Returns
        -------
        str or int or None
            The label of the selected option, the custom value, or None
            if nothing is selected.
        """
        if self.buttongroup.checkedButton():
            if self.check_default_value.isChecked():
                return self.buttongroup_default.checkedButton().text()
            return self.buttongroup.checkedButton().text()
        else:
            warn("Please select a method.", stacklevel=2)
            return None


class Quantitative(LayerCorrectorTreeProducer):
    """Recolor the dataset by a numeric node attribute.

    Parameters
    ----------
    napari_viewer : napari.Viewer
        The napari viewer.
    """

    color_signal = Signal()

    def __init__(self, napari_viewer):
        super().__init__(napari_viewer)
        self.colorbox = ColorBoxLabel(self)
        self.combobox_continuous = self.colorbox.combobox_continuous
        self.lT = self.get_lT()
        self.selected_attribute = QComboBox()
        if self.lT:
            self.selected_attribute.addItems(
                [str(None)]
                + filter_dicts_of_objects_by_values(self.lT, Number)
            )
        else:
            self.selected_attribute.addItem("None")

        validator = QDoubleValidator()
        self.min_input = QLineEdit()
        self.min_input.setValidator(validator)
        self.min_input.setPlaceholderText("Min")
        self.max_input = QLineEdit()
        self.max_input.setValidator(validator)
        self.max_input.setPlaceholderText("Max")

        self.data_range_label = QLabel("")
        self.selected_attribute.currentTextChanged.connect(
            self._on_attribute_changed
        )

        layout = QVBoxLayout()
        self.colorbox.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Minimum)
        layout.addWidget(
            Containerize(
                [QLabel("Selected attribute"), self.selected_attribute]
            )
        )
        layout.addWidget(self.data_range_label)
        layout.addWidget(
            Containerize(
                [
                    QLabel("Min:"),
                    self.min_input,
                    QLabel("Max:"),
                    self.max_input,
                ]
            )
        )
        self.miss_data = MissingData()

        color_button = QPushButton("Recolor Dataset")
        color_button.pressed.connect(self.generate_colors)
        reset_color_button = QPushButton("Reset Color of Dataset")
        reset_color_button.pressed.connect(self.reset_button_pr)
        cont = Containerize([color_button, reset_color_button])

        self.canvas_colorbar_checkbox = QCheckBox("Show colorbar on canvas")
        self.canvas_colorbar_checkbox.setChecked(True)
        self.canvas_colorbar_checkbox.toggled.connect(
            self._toggle_canvas_colorbar
        )

        layout.addWidget(
            Containerize([QLabel("Select Colormap"), self.colorbox])
        )
        row = QHBoxLayout()

        label = QLabel("Handle missing values:")
        row.addWidget(label, 0, Qt.AlignTop | Qt.AlignLeft)

        row.addWidget(self.miss_data, 1, Qt.AlignTop)

        layout.addLayout(row)
        layout.addWidget(self.canvas_colorbar_checkbox)
        layout.addWidget(cont)
        self.setLayout(layout)
        self.viewer.layers.selection.events.active.connect(self.layer_change)

    def _on_attribute_changed(self, attr: str):
        """Populate min/max inputs and data range label for the chosen attribute."""
        if (
            not attr
            or attr == "None"
            or self.lT is None
            or not hasattr(self.lT, attr)
        ):
            self.min_input.clear()
            self.max_input.clear()
            self.data_range_label.clear()
            return
        values = list(self.lT.__getattribute__(attr).values())
        if not values:
            self.min_input.clear()
            self.max_input.clear()
            self.data_range_label.clear()
            return
        data_min = float(np.nanmin(values))
        data_max = float(np.nanmax(values))
        self.min_input.setText(str(data_min))
        self.max_input.setText(str(data_max))
        self.data_range_label.setText(
            f"Data range: [{data_min:.4g}, {data_max:.4g}]"
        )

    def generate_colors(self):
        """Color every node by the selected attribute and missing-data method."""
        cell_color = {}
        selected_method = self.miss_data.selected()
        _cmap = self.colorbox.get_cmap()

        def cmap(x):
            return _cmap.map(x)[0]

        attr = self.selected_attribute.currentText()
        if attr == "None":
            warn("Please select a valid attribute", stacklevel=2)
            return
        attr_values = list(self.lT.__getattribute__(attr).values())
        data_min = min(attr_values)
        data_max = max(attr_values)
        min_text = self.min_input.text().strip()
        max_text = self.max_input.text().strip()
        try:
            min_val = float(min_text) if min_text else data_min
            max_val = float(max_text) if max_text else data_max
        except ValueError:
            show_warning("Min and Max must be valid numbers.")
            return
        if min_val > max_val:
            show_warning("Min must be less than or equal to Max.")
            return
        active_layer = _select_active_lt_layer(self.viewer)
        if active_layer is None:
            return

        existing_nodes = set(self.lT.__getattribute__(attr).values())
        nodes_with_missing_values = (
            set(active_layer.metadata["napari2lT"].values()) - existing_nodes
        )

        for node, value in self.lT.__getattribute__(attr).items():
            norm = float(
                np.clip((value - min_val) / (max_val - min_val), 0.0, 1.0)
            )
            cell_color[node] = cmap(norm)

        match selected_method:
            case "Black":
                ...
            case "Propagate from Ancestor":
                for node in nodes_with_missing_values:
                    if node not in self.lT.__getattribute__(attr):
                        prev_node = self.lT.get_ancestor_with_attribute(
                            node, attr
                        )
                        if prev_node != -1:
                            cell_color[node] = cell_color[prev_node]
                        else:
                            cell_color[node] = [0, 0, 0, 1]

            case "Propagate from Sibling":
                show_warning("Not implemented yet!")
                return
            case "Mean":
                mean_val = float(
                    np.clip(
                        (np.nanmean(attr_values) - min_val)
                        / (max_val - min_val),
                        0.0,
                        1.0,
                    )
                )
                for node in nodes_with_missing_values:
                    cell_color[node] = cmap(mean_val)
            case "Min":
                for node in nodes_with_missing_values:
                    cell_color[node] = cmap(0)
            case "Median":
                median = float(
                    np.clip(
                        (np.nanmedian(attr_values) - min_val)
                        / (max_val - min_val),
                        0.0,
                        1.0,
                    )
                )
                for node in nodes_with_missing_values:
                    cell_color[node] = cmap(median)
            case val if isinstance(val, float | int):
                norm_val = float(
                    np.clip((val - min_val) / (max_val - min_val), 0.0, 1.0)
                )
                for node in nodes_with_missing_values:
                    cell_color[node] = cmap(norm_val)

        face_colors = [
            cell_color.get(node, [0, 0, 0, 1])
            for point, node in active_layer.metadata["napari2lT"].items()
        ]
        active_layer.face_color = face_colors

        min_f, max_f = float(min_val), float(max_val)
        active_layer.metadata["node_recolor_colorbar"] = (
            attr,
            _cmap,
            min_f,
            max_f,
        )
        active_layer.face_colormap = _cmap
        active_layer.face_contrast_limits = (min_f, max_f)
        self._set_canvas_colorbar_visible(
            active_layer, self.canvas_colorbar_checkbox.isChecked()
        )

        self.color_signal.emit()

    def _set_canvas_colorbar_visible(self, layer, visible: bool) -> None:
        """Show or hide the vertical bottom-right canvas colorbar and layer name."""
        if hasattr(layer, "face_colorbar"):
            layer.face_colorbar.position = "bottom_right"
            layer.face_colorbar.visible = bool(visible)
        overlays = getattr(layer, "_overlays", {})
        if "layer_name" in overlays:
            overlays["layer_name"].position = "bottom_right"
            overlays["layer_name"].visible = bool(visible)

    def _toggle_canvas_colorbar(self, checked: bool):
        """Show or hide the napari canvas colorbar overlay on the active layer."""
        active_layer = _select_active_lt_layer(self.viewer)
        if (
            active_layer is not None
            and "node_recolor_colorbar" in active_layer.metadata
        ):
            self._set_canvas_colorbar_visible(active_layer, checked)

    def reset_button_pr(self):
        # First reset the face colors
        """Restore the original colors of the dataset."""
        active_layer = _select_active_lt_layer(self.viewer)
        if active_layer is not None:
            original_colors = active_layer.metadata["default_colors"]
            active_layer.face_color = original_colors
            active_layer.metadata.pop("node_recolor_colorbar", None)
            self._set_canvas_colorbar_visible(active_layer, False)
            self.color_signal.emit()

    def layer_change(self):
        """List the numeric attributes of the new active LineageTree."""
        self.lT = self.get_lT()
        if self.lT:
            # Only emit essential settings, preserve visual customizations
            self.selected_attribute.clear()
            self.selected_attribute.addItems(
                [str(None)]
                + filter_dicts_of_objects_by_values(self.lT, Number)
            )
            active_layer = _select_active_lt_layer(self.viewer)
            if (
                active_layer is not None
                and "node_recolor_colorbar" in active_layer.metadata
                and hasattr(active_layer, "face_colorbar")
            ):
                self.canvas_colorbar_checkbox.blockSignals(True)
                self.canvas_colorbar_checkbox.setChecked(
                    active_layer.face_colorbar.visible
                )
                self.canvas_colorbar_checkbox.blockSignals(False)
        else:
            self.selected_attribute.clear()
            self.selected_attribute.addItems([str(None)])


class Qualitative(QWidget):
    """Placeholder for recoloring by qualitative attributes (not implemented)."""


class Coloring(LayerCorrectorTreeProducer):
    """Node based Recoloring tab: quantitative or qualitative attributes.

    Only quantitative attributes are supported for now.

    Parameters
    ----------
    napari_viewer : napari.Viewer
        The napari viewer.
    """

    name = "coloring"

    def __init__(self, napari_viewer):
        super().__init__(napari_viewer=napari_viewer)
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 30, 0, 0)
        layout.setAlignment(Qt.AlignTop)

        self.quant = Quantitative(napari_viewer=napari_viewer)
        layout.addWidget(self.quant)

        self.setLayout(layout)

        current_dir = os.path.dirname(os.path.abspath(__file__))
        with open(
            os.path.join(current_dir, "node_recolor.html"),
            encoding="utf-8",
        ) as f:
            txt = f.read()
        self.node_tooltip = TooltipButton(txt)
        self.node_tooltip.setParent(self)
        self.node_tooltip.move(self.width() - self.node_tooltip.width(), 0)

    def resizeEvent(self, event):
        """Keep the help button in the top right corner.

        Parameters
        ----------
        event : QResizeEvent
            The resize event.
        """
        super().resizeEvent(event)
        self.node_tooltip.move(self.width() - self.node_tooltip.width(), 0)
